"""FinanceTracker — Professional, minimalist Windows 11 desktop financial tracker."""

from __future__ import annotations

import queue
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from pathlib import Path

from ui.update_dialog import UpdateNotificationDialog
from ui.update_progress import UpdateProgressDialog
from updater.manager import UpdateManager
from updater.update_checker import ReleaseInfo, UpdateCheckResult
from updater.update_downloader import DownloadResult
from updater.version_manager import get_current_version

from .config import AppConfig, load_config, save_config
from .constants import (
    APP_ICON_PATH,
    APP_NAME,
    APP_TITLE,
    INSTRUMENT_MAP,
    LOGO_20_PATH,
    MAX_FONT_SIZE,
    MAX_HEIGHT,
    MAX_WIDTH,
    MIN_FONT_SIZE,
    MIN_HEIGHT,
    MIN_WIDTH,
)
from .data_provider import (
    MarketPoller,
    MarketSnapshot,
    RateQuote,
    format_change,
    format_tr_number,
)
from .themes import blend_hex
from .ui_components import (
    ChangeBadge,
    FluentIconButton,
    FontSet,
    TooltipManager,
    resolve_fonts,
)
from .ui_settings import SettingsDialog
from .win_native import (
    MonitorInfo,
    TrayAndHotkeyController,
    apply_widget_window_style,
    apply_window_round_region,
    ensure_position_visible,
    get_monitors,
    is_desktop_foreground,
    is_window_obscured_by_show_desktop,
    restore_and_raise_window,
    send_window_to_bottom,
)

RESIZE_EDGE_PX = 7


@dataclass
class _RowWidgets:
    """Reusable widget pool entry for a single financial row (prevents RAM growth)."""
    code: str
    category: str
    full_name: str
    short_name: str
    container: tk.Frame
    name_cell: tk.Frame
    symbol_lbl: tk.Label
    name_lbl: tk.Label
    buy_lbl: tk.Label
    sell_lbl: tk.Label
    badge: ChangeBadge
    sep: tk.Frame
    hovered: bool = False
    symbol_visible: bool = True
    last_buy: str = ""
    last_sell: str = ""
    last_name: str = ""
    last_chg_state: str = ""  # "up" | "down" | "flat" | "none"


class FinanceTrackerApp:
    """Main FinanceTracker desktop widget application."""

    def __init__(self, entry_script: Path) -> None:
        self._entry_script = entry_script.resolve()
        self._cfg: AppConfig = load_config()
        self._queue: queue.Queue[tuple[str, object]] = queue.Queue()

        self._snapshot: MarketSnapshot | None = None
        self._status_state: str = "refreshing"  # "ok" | "refreshing" | "error"
        self._last_error: str = ""
        self._visible: bool = not self._cfg.start_hidden
        self._settings_win: SettingsDialog | None = None
        self._update_dialog: UpdateNotificationDialog | None = None
        self._progress_dialog: UpdateProgressDialog | None = None
        self._save_timer_id: str | None = None
        self._closing: bool = False
        self._was_obscured_by_desktop: bool = False

        # Drag / resize state
        self._drag_mode: str = ""
        self._start_ptr_x: int = 0
        self._start_ptr_y: int = 0
        self._start_win_x: int = 0
        self._start_win_y: int = 0
        self._start_win_w: int = 0
        self._start_win_h: int = 0

        # Create frameless root window
        self.root = tk.Tk()
        self.root.title(APP_TITLE)
        self.root.overrideredirect(True)
        self.root.attributes("-alpha", self._cfg.alpha)
        self.root.attributes("-topmost", False if self._cfg.pin_to_desktop else self._cfg.always_on_top)

        if APP_ICON_PATH.exists():
            try:
                self.root.iconbitmap(default=str(APP_ICON_PATH))
            except Exception:
                pass

        self._fonts: FontSet = resolve_fonts(self.root)
        self._tooltips = TooltipManager(self.root, self._fonts.ui_regular)
        self._logo_img: tk.PhotoImage | None = None
        if LOGO_20_PATH.exists():
            try:
                self._logo_img = tk.PhotoImage(file=str(LOGO_20_PATH))
            except Exception:
                self._logo_img = None

        # Ensure minimum dimensions prevent any column clipping
        self._cfg.width = max(MIN_WIDTH, self._cfg.width)
        self._cfg.height = max(MIN_HEIGHT, self._cfg.height)

        x, y = ensure_position_visible(self._cfg.x, self._cfg.y, self._cfg.width, self._cfg.height)
        self._cfg.x, self._cfg.y = x, y
        self.root.geometry(f"{self._cfg.width}x{self._cfg.height}+{x}+{y}")

        self._rows: dict[str, _RowWidgets] = {}
        self._icon_buttons: dict[str, FluentIconButton] = {}
        self._grip_dots: list[int] = []
        self._col_metrics: tuple[int, int, int, int] = (76, 76, 72, 20)  # buy_w, sell_w, badge_w, badge_h

        self._build_layout()
        self._rebuild_rows()

        self.root.update_idletasks()
        self._apply_native_chrome(update_region=True)
        if self._cfg.pin_to_desktop and self._visible:
            send_window_to_bottom(self._get_native_hwnd())

        if not self._visible:
            self.root.withdraw()

        self._poller = MarketPoller(
            self._queue,
            interval_seconds=self._cfg.refresh_seconds,
            data_source=self._cfg.data_source,
            selected_codes=self._cfg.selected_codes,
        )
        self._poller.start()

        self._tray = TrayAndHotkeyController(
            event_queue=self._queue,
            state_provider=self._get_tray_state,
            initial_hotkey=self._cfg.hotkey,
        )
        self._tray.start()

        # Non-blocking background update manager (never blocks startup or market polling)
        self._updater = UpdateManager(
            event_queue=self._queue,
            prefs_provider=lambda: self._cfg.updates,
        )
        self._updater.start_background_schedule(startup_delay_seconds=4.0)

        self.root.protocol("WM_DELETE_WINDOW", self.shutdown)
        self.root.after(120, self._poll_queue)

    def _get_native_hwnd(self) -> int:
        try:
            return int(self.root.winfo_id())
        except Exception:
            return 0

    def _is_movement_locked(self) -> bool:
        """Pinned-to-desktop (raptiyeli) or explicitly locked widgets cannot be dragged/resized."""
        return self._cfg.pin_to_desktop or self._cfg.lock_position

    def _apply_native_chrome(self, update_region: bool = False) -> None:
        hwnd = self._get_native_hwnd()
        if not hwnd:
            return
        p = self._cfg.active_palette()
        blur_opacity = max(0.50, min(0.92, self._cfg.alpha * 0.85))
        apply_widget_window_style(
            hwnd,
            rounded=self._cfg.corner_radius > 0,
            tool_window=True,
            blur_enabled=self._cfg.blur_enabled,
            tint_hex=p["bg"],
            border_hex=p["border"],
            dark_mode=(self._cfg.theme_mode == "dark"),
            blur_opacity=blur_opacity,
        )
        if update_region:
            w = max(self._cfg.width, self.root.winfo_width())
            h = max(self._cfg.height, self.root.winfo_height())
            apply_window_round_region(hwnd, w, h, self._cfg.corner_radius)

    def _get_tray_state(self) -> dict[str, object]:
        return {
            "visible": self._visible,
            "theme_mode": self._cfg.theme_mode,
            "pin_to_desktop": self._cfg.pin_to_desktop,
            "always_on_top": self._cfg.always_on_top,
            "lock_position": self._cfg.lock_position,
            "hotkey": self._cfg.hotkey,
        }

    # --- Icons & Tooltips ---

    def _icon_glyph(self, name: str) -> str:
        if self._fonts.icon:
            fluent = {
                "sun": "\uE706",
                "moon": "\uE708",
                "refresh": "\uE72C",
                "pin": "\uE718",
                "settings": "\uE713",
                "hide": "\uE921",
                "close": "\uE8BB",
            }
            return fluent.get(name, "•")
        fallback = {
            "sun": "☀",
            "moon": "☾",
            "refresh": "↻",
            "pin": "⌖",
            "settings": "⚙",
            "hide": "—",
            "close": "✕",
        }
        return fallback.get(name, "•")

    def _status_tooltip_text(self) -> str:
        if self._status_state == "ok":
            return "Piyasa bağlantısı aktif"
        if self._status_state == "error":
            return "Bağlantı bekleniyor — otomatik yeniden denenecek"
        return "Veriler güncelleniyor..."

    # --- Layout Construction ---

    def _build_layout(self) -> None:
        # Subtle 1px outer frame (visible cleanly on all Windows versions)
        self._border_frame = tk.Frame(self.root, padx=1, pady=1)
        self._border_frame.pack(fill="both", expand=True)

        self._main_frame = tk.Frame(self._border_frame)
        self._main_frame.pack(fill="both", expand=True)

        # 1. Header Bar
        self._header = tk.Frame(self._main_frame, padx=12, pady=8)
        self._header.pack(fill="x")

        if self._logo_img is not None:
            self._logo_lbl = tk.Label(self._header, image=self._logo_img, bd=0, highlightthickness=0)
            self._logo_lbl.pack(side="left", padx=(0, 7))
        else:
            self._logo_lbl = None

        self._title_lbl = tk.Label(self._header, text=APP_NAME, font=(self._fonts.ui_semibold, 10))
        self._title_lbl.pack(side="left")

        # Subtle live market status dot right beside app title
        self._status_canvas = tk.Canvas(self._header, width=12, height=12, highlightthickness=0, bd=0)
        self._status_canvas.pack(side="left", padx=(7, 0), pady=(1, 0))
        self._status_halo = self._status_canvas.create_oval(1, 1, 11, 11, fill="", outline="", width=0)
        self._status_dot = self._status_canvas.create_oval(3, 3, 9, 9, fill="#D8B454", outline="", width=0)
        self._tooltips.attach(self._status_canvas, self._status_tooltip_text)

        # Uniform Fluent icon buttons (right to left)
        icon_font_spec = (self._fonts.icon, 9) if self._fonts.icon else (self._fonts.ui_regular, 9)
        btn_specs = (
            ("close", "close", self.shutdown, lambda: "Uygulamayı kapat", True),
            (
                "hide",
                "hide",
                self.hide_widget,
                lambda: f"Sistem tepsisine gizle ({self._cfg.hotkey})"
                if self._cfg.hotkey != "Kapalı"
                else "Sistem tepsisine gizle",
                False,
            ),
            ("settings", "settings", self.open_settings, lambda: "Ayarlar ve renk paleti", False),
            (
                "pin",
                "pin",
                self.toggle_pin_to_desktop,
                lambda: "Masaüstüne sabitlendi (En altta ve kilitli — açmak için tıkla)"
                if self._cfg.pin_to_desktop
                else "Masaüstüne sabitle (Daima en altta tut ve konumu kilitle)",
                False,
            ),
            ("refresh", "refresh", self.request_refresh, lambda: "Verileri şimdi yenile", False),
            (
                "theme",
                "sun" if self._cfg.theme_mode == "dark" else "moon",
                self.toggle_theme,
                lambda: "Açık temaya geç" if self._cfg.theme_mode == "dark" else "Koyu temaya geç",
                False,
            ),
        )
        for key, glyph_key, cb, tip_fn, is_danger in btn_specs:
            btn = FluentIconButton(
                self._header,
                glyph=self._icon_glyph(glyph_key),
                font_spec=icon_font_spec,
                command=cb,
                size=24,
                danger=is_danger,
            )
            btn.canvas.pack(side="right", padx=(2, 0))
            self._tooltips.attach(btn.canvas, tip_fn)
            self._icon_buttons[key] = btn

        self._header_divider = tk.Frame(self._main_frame, height=1)
        self._header_divider.pack(fill="x")

        # 2. Table Column Header
        self._col_header = tk.Frame(self._main_frame, padx=14, pady=6)
        self._col_header.pack(fill="x")
        self._col_name_lbl = tk.Label(self._col_header, text="VARLIK", anchor="w")
        self._col_buy_lbl = tk.Label(self._col_header, text="ALIŞ", anchor="e")
        self._col_sell_lbl = tk.Label(self._col_header, text="SATIŞ", anchor="e")
        self._col_chg_lbl = tk.Label(self._col_header, text="DEĞİŞİM", anchor="e")

        self._col_divider = tk.Frame(self._main_frame, height=1)
        self._col_divider.pack(fill="x", padx=14)

        # 3. Scrollable Financial Data Rows Container (auto-scrolls when rows exceed height)
        self._rows_host = tk.Frame(self._main_frame)
        self._rows_host.pack(fill="both", expand=True, pady=(2, 2))

        self._rows_canvas = tk.Canvas(self._rows_host, highlightthickness=0, bd=0)
        self._rows_canvas.pack(side="left", fill="both", expand=True)

        # Ultra-minimal 5px scroll indicator (auto-hides when all rows fit)
        self._scroll_track = tk.Canvas(self._rows_host, width=5, highlightthickness=0, bd=0)
        self._scroll_thumb = self._scroll_track.create_rectangle(1, 0, 4, 0, fill="", outline="", width=0)
        self._scroll_track_visible = False

        self._rows_frame = tk.Frame(self._rows_canvas, padx=8)
        self._rows_win_id = self._rows_canvas.create_window(
            (0, 0), window=self._rows_frame, anchor="nw"
        )
        self._rows_canvas.bind("<Configure>", self._on_rows_canvas_configure)
        self._rows_frame.bind("<Configure>", self._on_rows_content_configure)
        self._scroll_track.bind("<Button-1>", self._on_scroll_track_drag)
        self._scroll_track.bind("<B1-Motion>", self._on_scroll_track_drag)

        # 4. Compact Footer Bar (No provider/Truncgil brand text)
        self._footer_divider = tk.Frame(self._main_frame, height=1)
        self._footer_divider.pack(fill="x")

        self._footer_bar = tk.Frame(self._main_frame, height=24, padx=12)
        self._footer_bar.pack(fill="x", side="bottom")
        self._footer_bar.pack_propagate(False)

        self._footer_left = tk.Label(
            self._footer_bar,
            text="Veriler yükleniyor...",
            font=(self._fonts.ui_regular, 8),
            anchor="w",
        )
        self._footer_left.pack(side="left")

        self._resize_grip = tk.Canvas(
            self._footer_bar,
            width=12,
            height=12,
            highlightthickness=0,
            bd=0,
            cursor="size_nw_se",
        )
        self._resize_grip.pack(side="right", padx=(6, 0))
        for cx, cy in ((9, 3), (5, 7), (9, 7), (1, 11), (5, 11), (9, 11)):
            self._grip_dots.append(
                self._resize_grip.create_oval(cx - 1, cy - 1, cx + 1, cy + 1, fill="#666", outline="")
            )

        self._footer_right = tk.Label(
            self._footer_bar,
            text="",
            font=(self._fonts.ui_regular, 8),
            anchor="e",
        )
        self._footer_right.pack(side="right")

        # Global drag / edge-resize / scroll / context menu bindings
        self.root.bind("<ButtonPress-1>", self._on_pointer_down)
        self.root.bind("<B1-Motion>", self._on_pointer_move)
        self.root.bind("<ButtonRelease-1>", self._on_pointer_up)
        self.root.bind("<Motion>", self._on_pointer_hover)
        self.root.bind("<MouseWheel>", self._on_mouse_wheel)
        self.root.bind("<Button-3>", self._show_context_menu)
        self.root.bind("<FocusIn>", self._on_focus_in)

    # --- Responsive Metric Computation & Vertical Scrolling ---

    def _effective_font_size(self) -> int:
        # Scale smoothly with widget width so shrinking height allows comfortable vertical scrolling
        w_based = int(self._cfg.width / 41.0)
        return max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, w_based))

    def _on_rows_canvas_configure(self, event: tk.Event) -> None:
        self._rows_canvas.itemconfigure(self._rows_win_id, width=max(1, event.width))
        self._sync_scroll_state()

    def _on_rows_content_configure(self, _event: tk.Event) -> None:
        self._sync_scroll_state()

    def _is_scrollable(self) -> bool:
        try:
            view_h = self._rows_canvas.winfo_height()
            content_h = self._rows_frame.winfo_reqheight()
            return view_h > 4 and content_h > view_h + 2
        except Exception:
            return False

    def _sync_scroll_state(self) -> None:
        try:
            view_h = max(1, self._rows_canvas.winfo_height())
            view_w = max(1, self._rows_canvas.winfo_width())
            content_h = max(1, self._rows_frame.winfo_reqheight())

            if content_h > view_h + 2:
                # Overflow -> natural content height & smooth vertical scrolling
                self._rows_canvas.itemconfigure(self._rows_win_id, height=content_h)
                self._rows_canvas.configure(scrollregion=(0, 0, view_w, content_h))
                if not self._scroll_track_visible:
                    self._scroll_track.pack(side="right", fill="y", padx=(0, 3), pady=2)
                    self._scroll_track_visible = True
                top_frac, bot_frac = self._rows_canvas.yview()
                track_h = max(1, self._scroll_track.winfo_height() or view_h)
                y0 = max(0, int(top_frac * track_h))
                y1 = max(y0 + 18, min(track_h, int(bot_frac * track_h)))
                if y1 > track_h:
                    y1 = track_h
                    y0 = max(0, y1 - 18)
                self._scroll_track.coords(self._scroll_thumb, 1, y0, 4, y1)
            else:
                # All rows fit -> stretch rows frame to fill 100% of vertical space (zero empty gap)
                self._rows_canvas.itemconfigure(self._rows_win_id, height=view_h)
                self._rows_canvas.configure(scrollregion=(0, 0, view_w, view_h))
                self._rows_canvas.yview_moveto(0.0)
                if self._scroll_track_visible:
                    self._scroll_track.pack_forget()
                    self._scroll_track_visible = False
        except Exception:
            pass

    def _on_mouse_wheel(self, event: tk.Event) -> None:
        if not self._is_scrollable() or not event.delta:
            return
        steps = -1 if event.delta > 0 else 1
        # Smooth proportional scroll (~28px per wheel notch)
        content_h = max(1, self._rows_frame.winfo_reqheight())
        view_h = max(1, self._rows_canvas.winfo_height())
        max_scroll = max(1, content_h - view_h)
        top_frac, _ = self._rows_canvas.yview()
        cur_px = top_frac * content_h
        next_px = max(0.0, min(float(max_scroll), cur_px + steps * 28.0))
        self._rows_canvas.yview_moveto(next_px / content_h)
        self._sync_scroll_state()

    def _on_scroll_track_drag(self, event: tk.Event) -> str:
        if not self._is_scrollable():
            return "break"
        track_h = max(1, self._scroll_track.winfo_height())
        frac = max(0.0, min(1.0, event.y / track_h))
        view_h = max(1, self._rows_canvas.winfo_height())
        content_h = max(1, self._rows_frame.winfo_reqheight())
        max_frac = max(0.0, (content_h - view_h) / content_h)
        self._rows_canvas.yview_moveto(min(max_frac, frac * max_frac))
        self._sync_scroll_state()
        return "break"

    def _compute_column_metrics(self, fs: int) -> tuple[int, int, int, int]:
        """Measure exact pixel widths for Alış, Satış, and ChangeBadge using active Bold tabular fonts."""
        num_font = tkfont.Font(root=self.root, font=(self._fonts.num_regular, fs, "bold"))
        pill_fs = max(7, fs - 2)
        pill_font = tkfont.Font(root=self.root, font=(self._fonts.num_regular, pill_fs, "bold"))

        sample = "99.999,99" if self._cfg.width < 320 else "999.999,99"
        price_w = max(42, num_font.measure(sample) + 6)
        pill_sample = "▲ +9,99%" if self._cfg.width < 300 else "▲ +99,99%"
        badge_w = max(48, pill_font.measure(pill_sample) + (10 if fs <= 7 else 14))
        badge_h = max(16, int(fs * 2.05))
        return price_w, price_w, badge_w, badge_h

    def _apply_column_grid(self, parent: tk.Frame) -> None:
        buy_w, sell_w, badge_w, _ = self._col_metrics
        fs = self._effective_font_size()
        name_min = max(44, int(fs * 7.5))
        col_gap = 4 if self._cfg.width < 300 else 8
        parent.columnconfigure(0, weight=1, minsize=name_min)
        parent.columnconfigure(1, weight=0, minsize=buy_w)
        parent.columnconfigure(2, weight=0, minsize=sell_w)
        if self._cfg.show_change:
            parent.columnconfigure(3, weight=0, minsize=badge_w + col_gap)
        else:
            parent.columnconfigure(3, weight=0, minsize=0)

    def _truncate_name(self, name: str, max_px: int, font_obj: tkfont.Font) -> str:
        if max_px <= 20 or font_obj.measure(name) <= max_px:
            return name
        ellipsis = "…"
        lo, hi = 1, len(name)
        best = name[:1] + ellipsis
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = name[:mid].rstrip() + ellipsis
            if font_obj.measure(cand) <= max_px:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    def _update_truncated_names(self) -> None:
        fs = self._effective_font_size()
        buy_w, sell_w, badge_w, _ = self._col_metrics
        compact_w = self._cfg.width < 310
        show_symbol = self._cfg.width >= 325
        col_gap = 4 if self._cfg.width < 300 else 8
        fixed_cols = buy_w + sell_w + (badge_w + col_gap if self._cfg.show_change else 0)
        chrome_x = 32 if compact_w else (84 if show_symbol else 44)
        avail_name_px = max(36, self._cfg.width - fixed_cols - chrome_x)
        name_font = tkfont.Font(root=self.root, family=self._fonts.ui_semibold, size=fs)
        for rw in self._rows.values():
            if show_symbol != rw.symbol_visible:
                if show_symbol:
                    rw.symbol_lbl.pack(side="left", padx=(0, 8), before=rw.name_lbl)
                else:
                    rw.symbol_lbl.pack_forget()
                rw.symbol_visible = show_symbol
            source_name = rw.short_name if self._cfg.width < 285 else rw.full_name
            disp = self._truncate_name(source_name, avail_name_px, name_font)
            if rw.last_name != disp:
                rw.name_lbl.configure(text=disp)
                rw.last_name = disp

    def _rebuild_rows(self) -> None:
        """Create fixed widget pool for currently selected financial instruments."""
        for child in self._rows_frame.winfo_children():
            child.destroy()
        self._rows.clear()

        fs = self._effective_font_size()
        self._col_metrics = self._compute_column_metrics(fs)
        _, _, badge_w, badge_h = self._col_metrics

        self._apply_column_grid(self._col_header)
        self._col_name_lbl.grid(row=0, column=0, sticky="w")
        self._col_buy_lbl.grid(row=0, column=1, sticky="e", padx=(6, 0))
        self._col_sell_lbl.grid(row=0, column=2, sticky="e", padx=(8, 0))
        if self._cfg.show_change:
            self._col_chg_lbl.grid(row=0, column=3, sticky="e", padx=(8, 0))
        else:
            self._col_chg_lbl.grid_forget()

        codes = self._cfg.selected_codes
        pad_y = 4 if self._cfg.compact_rows else 6

        for idx, code in enumerate(codes):
            inst = INSTRUMENT_MAP.get(code)
            if not inst:
                continue

            row_frame = tk.Frame(self._rows_frame, padx=6)
            row_frame.pack(fill="both", expand=True)
            self._apply_column_grid(row_frame)
            row_frame.rowconfigure(0, weight=1)

            name_cell = tk.Frame(row_frame)
            name_cell.grid(row=0, column=0, sticky="w", pady=pad_y)

            sym_text = inst.symbol or inst.short[:3]
            symbol_lbl = tk.Label(
                name_cell,
                text=sym_text,
                width=4,
                anchor="center",
                padx=3,
                pady=1,
            )
            symbol_lbl.pack(side="left", padx=(0, 8))

            name_lbl = tk.Label(name_cell, text=inst.name, anchor="w")
            name_lbl.pack(side="left")

            buy_lbl = tk.Label(row_frame, text="—", anchor="e", pady=pad_y)
            sell_lbl = tk.Label(row_frame, text="—", anchor="e", pady=pad_y)

            buy_lbl.grid(row=0, column=1, sticky="e", padx=(6, 0))
            sell_lbl.grid(row=0, column=2, sticky="e", padx=(8, 0))

            badge = ChangeBadge(row_frame, width=badge_w, height=badge_h)
            if self._cfg.show_change:
                badge.canvas.grid(row=0, column=3, sticky="e", padx=(8, 0), pady=pad_y)

            sep = tk.Frame(self._rows_frame, height=1)
            if idx < len(codes) - 1:
                sep.pack(fill="x", padx=6)

            rw = _RowWidgets(
                code=code,
                category=inst.category,
                full_name=inst.name,
                short_name=inst.short,
                container=row_frame,
                name_cell=name_cell,
                symbol_lbl=symbol_lbl,
                name_lbl=name_lbl,
                buy_lbl=buy_lbl,
                sell_lbl=sell_lbl,
                badge=badge,
                sep=sep,
            )
            self._rows[code] = rw

            # Bind subtle row hover across all child widgets of the row
            for w in (row_frame, name_cell, symbol_lbl, name_lbl, buy_lbl, sell_lbl, badge.canvas):
                w.bind("<Enter>", lambda _e, r=rw: self._set_row_hover(r, True), add="+")
                w.bind("<Leave>", lambda _e, r=rw: self._on_row_leave(r), add="+")

        self._apply_theme()
        self._render_quotes()

    # --- Subtle Row Hover Interaction ---

    def _on_row_leave(self, rw: _RowWidgets) -> None:
        # Only un-hover when pointer actually exits the row container bounds
        try:
            px = self.root.winfo_pointerx()
            py = self.root.winfo_pointery()
            rx = rw.container.winfo_rootx()
            ry = rw.container.winfo_rooty()
            if rx <= px <= rx + rw.container.winfo_width() and ry <= py <= ry + rw.container.winfo_height():
                return
        except Exception:
            pass
        self._set_row_hover(rw, False)

    def _set_row_hover(self, rw: _RowWidgets, hovered: bool) -> None:
        if rw.hovered == hovered:
            return
        rw.hovered = hovered
        self._style_single_row(rw)

    def _style_single_row(self, rw: _RowWidgets) -> None:
        p = self._cfg.active_palette()
        row_bg = p["surface"] if rw.hovered else p["bg"]
        buy_col = blend_hex(p["text"], p["muted"], 0.28)

        # Subtle refined symbol tag: muted gold for gold/metals, clean neutral for currencies
        if rw.category == "Altın":
            sym_bg = blend_hex(row_bg, p["accent"], 0.16)
            sym_fg = p["accent"]
        elif rw.category == "Emtia":
            sym_bg = blend_hex(row_bg, p["muted"], 0.22)
            sym_fg = blend_hex(p["text"], p["muted"], 0.25)
        else:
            sym_bg = blend_hex(row_bg, p["border"], 0.65)
            sym_fg = p["muted"]

        rw.container.configure(bg=row_bg)
        rw.name_cell.configure(bg=row_bg)
        rw.symbol_lbl.configure(bg=sym_bg, fg=sym_fg)
        rw.name_lbl.configure(bg=row_bg, fg=p["text"])
        rw.buy_lbl.configure(bg=row_bg, fg=buy_col)
        rw.sell_lbl.configure(bg=row_bg, fg=p["text"])
        rw.badge.set_host_bg(row_bg)

    # --- Theme & Typography Application ---

    def _apply_theme(self) -> None:
        p = self._cfg.active_palette()
        bg = p["bg"]
        surf = p["surface"]
        border = p["border"]
        text = p["text"]
        muted = p["muted"]
        sep_col = blend_hex(bg, border, 0.72)

        fs = self._effective_font_size()
        self._col_metrics = self._compute_column_metrics(fs)
        _, _, badge_w, badge_h = self._col_metrics

        title_fs = max(9, min(11, fs))
        col_fs = max(7, min(8, fs - 2))
        sym_fs = max(7, min(8, fs - 2))
        pill_fs = max(7, min(10, fs - 2))
        compact_h = self._cfg.height < 190
        compact_w = self._cfg.width < 300
        row_pad_y = 2 if compact_h else (3 if self._cfg.compact_rows else 6)
        hdr_pad_y = 4 if compact_h else 8
        hdr_pad_x = 8 if compact_w else 12
        col_pad_x = 8 if compact_w else 14
        col_pad_y = 2 if compact_h else 6

        # Crisp ClearType Semibold / true native Bold fonts (zero pixelation, tabular digits)
        name_font = (self._fonts.ui_semibold, fs)
        sym_font = (self._fonts.num_regular, sym_fs, "bold")
        buy_font = (self._fonts.num_regular, fs, "bold")
        sell_font = (self._fonts.num_regular, fs, "bold")
        pill_font = (self._fonts.num_regular, pill_fs, "bold")

        self.root.configure(bg=border)
        self.root.attributes("-alpha", self._cfg.alpha)
        self.root.attributes("-topmost", False if self._cfg.pin_to_desktop else self._cfg.always_on_top)

        self._border_frame.configure(bg=border)
        self._main_frame.configure(bg=bg)

        # Header (gracefully hides title text at ultra-compact width so buttons stay crisp)
        self._header.configure(bg=surf, padx=hdr_pad_x, pady=hdr_pad_y)
        if self._logo_lbl is not None:
            self._logo_lbl.configure(bg=surf)
        self._title_lbl.configure(bg=surf, fg=text, font=(self._fonts.ui_semibold, title_fs))
        if self._cfg.width < 295:
            self._title_lbl.pack_forget()
        elif not self._title_lbl.winfo_ismapped():
            self._title_lbl.pack(side="left", before=self._status_canvas)
        self._status_canvas.configure(bg=surf)
        self._update_status_dot()

        if "theme" in self._icon_buttons:
            self._icon_buttons["theme"].set_glyph(
                self._icon_glyph("sun" if self._cfg.theme_mode == "dark" else "moon")
            )
        if "pin" in self._icon_buttons:
            self._icon_buttons["pin"].set_active(self._cfg.pin_to_desktop)
        for btn in self._icon_buttons.values():
            btn.apply_theme(p, surf)

        self._tooltips.set_theme(surf, text, border)
        self._header_divider.configure(bg=border)

        # Column Header
        self._col_header.configure(bg=bg, padx=col_pad_x, pady=col_pad_y)
        self._apply_column_grid(self._col_header)
        for lbl in (self._col_name_lbl, self._col_buy_lbl, self._col_sell_lbl, self._col_chg_lbl):
            lbl.configure(bg=bg, fg=muted, font=(self._fonts.ui_semibold, col_fs))
        self._col_divider.configure(bg=sep_col)

        # Data Rows
        self._rows_host.configure(bg=bg)
        self._rows_canvas.configure(bg=bg)
        self._scroll_track.configure(bg=bg)
        self._scroll_track.itemconfigure(self._scroll_thumb, fill=blend_hex(bg, muted, 0.55))
        self._rows_frame.configure(bg=bg, padx=4 if compact_w else 8)
        cell_gap = 4 if compact_w else 8
        for rw in self._rows.values():
            rw.container.configure(padx=4 if compact_w else 6)
            self._apply_column_grid(rw.container)
            rw.name_cell.grid_configure(pady=row_pad_y)
            rw.symbol_lbl.configure(font=sym_font)
            rw.name_lbl.configure(font=name_font)
            rw.buy_lbl.configure(font=buy_font, pady=row_pad_y)
            rw.buy_lbl.grid_configure(padx=(cell_gap // 2, 0))
            rw.sell_lbl.configure(font=sell_font, pady=row_pad_y)
            rw.sell_lbl.grid_configure(padx=(cell_gap, 0))
            rw.badge.resize(badge_w, badge_h, pill_font)
            if self._cfg.show_change:
                rw.badge.canvas.grid_configure(padx=(cell_gap, 0), pady=row_pad_y)
            rw.sep.configure(bg=sep_col)
            self._style_single_row(rw)

        self._update_truncated_names()

        # Footer
        self._footer_divider.configure(bg=border)
        foot_fs = 7 if compact_w or compact_h else 8
        self._footer_bar.configure(bg=surf, height=20 if compact_h else 24, padx=hdr_pad_x)
        self._footer_left.configure(bg=surf, fg=muted, font=(self._fonts.ui_semibold, foot_fs))
        self._footer_right.configure(bg=surf, fg=muted, font=(self._fonts.ui_semibold, foot_fs))
        self._update_footer_meta()

        locked = self._is_movement_locked()
        self._resize_grip.configure(bg=surf, cursor="arrow" if locked else "size_nw_se")
        dot_col = blend_hex(surf, muted, 0.20 if locked else 0.65)
        for dot_id in self._grip_dots:
            self._resize_grip.itemconfigure(dot_id, fill=dot_col)

        self._render_quotes(force_badge_recolor=True)
        self._sync_scroll_state()
        self._apply_native_chrome(update_region=False)

    def _update_status_dot(self) -> None:
        p = self._cfg.active_palette()
        if self._status_state == "ok":
            col = p["up"]
        elif self._status_state == "error":
            col = p["down"]
        else:
            col = p["accent"]
        halo = blend_hex(p["surface"], col, 0.25)
        self._status_canvas.itemconfigure(self._status_halo, fill=halo)
        self._status_canvas.itemconfigure(self._status_dot, fill=col)

    def _update_footer_meta(self) -> None:
        sec = self._cfg.refresh_seconds
        interval_txt = f"{sec // 60} dk" if sec >= 60 and sec % 60 == 0 else f"{sec} sn"
        self._footer_right.configure(text=f"Oto · {interval_txt}")

    # --- Market Data Rendering (Zero Allocation / Dirty Checked) ---

    def _render_quotes(self, force_badge_recolor: bool = False) -> None:
        p = self._cfg.active_palette()
        bg = p["bg"]
        surf = p["surface"]
        up = p["up"]
        down = p["down"]
        muted = p["muted"]

        snap = self._snapshot
        if snap is None:
            return

        ts = snap.updated_at.strip()
        short_ts = ts.split(" ")[-1][:5] if " " in ts else ts[:5]
        if self._last_error:
            self._footer_left.configure(text=f"Son: {short_ts} · Bağlantı bekleniyor")
        else:
            self._footer_left.configure(text=f"Son güncelleme {short_ts}")

        tint = 0.16 if self._cfg.theme_mode == "dark" else 0.13
        up_bg = blend_hex(bg, up, tint)
        down_bg = blend_hex(bg, down, tint)
        neutral_bg = blend_hex(bg, surf, 0.85)

        for code, rw in self._rows.items():
            inst = INSTRUMENT_MAP.get(code)
            quote: RateQuote | None = snap.quotes.get(code)
            if not inst or not quote:
                if rw.last_buy != "—":
                    rw.buy_lbl.configure(text="—")
                    rw.last_buy = "—"
                if rw.last_sell != "—":
                    rw.sell_lbl.configure(text="—")
                    rw.last_sell = "—"
                if force_badge_recolor or rw.last_chg_state != "none":
                    rw.badge.set_value("—", neutral_bg, muted)
                    rw.last_chg_state = "none"
                continue

            buy_txt = format_tr_number(quote.buying, inst.decimals)
            sell_txt = format_tr_number(quote.selling, inst.decimals)
            if rw.last_buy != buy_txt:
                rw.buy_lbl.configure(text=buy_txt)
                rw.last_buy = buy_txt
            if rw.last_sell != sell_txt:
                rw.sell_lbl.configure(text=sell_txt)
                rw.last_sell = sell_txt

            if self._cfg.show_change:
                chg_txt = format_change(quote.change)
                if quote.change is None:
                    rw.badge.set_value("—", neutral_bg, muted)
                    rw.last_chg_state = "none"
                elif quote.change == 0:
                    rw.badge.set_value("0,00%", neutral_bg, muted)
                    rw.last_chg_state = "flat"
                elif quote.change > 0:
                    rw.badge.set_value(f"▲ {chg_txt}", up_bg, up)
                    rw.last_chg_state = "up"
                else:
                    rw.badge.set_value(f"▼ {chg_txt}", down_bg, down)
                    rw.last_chg_state = "down"

    # --- Queue Polling & Win+D (Show Desktop) Watchdog ---

    def _on_focus_in(self, _event: tk.Event) -> None:
        """Keep pinned widget strictly at desktop bottom even if clicked."""
        if self._cfg.pin_to_desktop and self._visible and not is_desktop_foreground():
            self.root.after(10, lambda: send_window_to_bottom(self._get_native_hwnd()))

    def _check_show_desktop_state(self) -> None:
        """Maintain desktop-layer Z-order when pinned and handle Win+D cleanly:
        - Pinned to desktop: ALWAYS stays underneath other apps (HWND_BOTTOM), never floats
          over them, and remains visible right on the desktop when Win+D is pressed.
        - Unpinned: on Win+D cleanly transitions to hidden/tray mode so tray/hotkey restores it.
        """
        if not self._visible or self._drag_mode:
            self._was_obscured_by_desktop = False
            return

        hwnd = self._get_native_hwnd()
        if not hwnd:
            return

        obscured = is_window_obscured_by_show_desktop(hwnd)
        if self._cfg.pin_to_desktop:
            if obscured:
                try:
                    self.root.deiconify()
                except Exception:
                    pass
                restore_and_raise_window(hwnd, topmost=False, activate=False)
            elif not is_desktop_foreground():
                send_window_to_bottom(hwnd)
            self._was_obscured_by_desktop = False
            return

        if obscured:
            if self._cfg.always_on_top:
                try:
                    self.root.deiconify()
                except Exception:
                    pass
                restore_and_raise_window(hwnd, topmost=True, activate=False)
                self._was_obscured_by_desktop = False
            elif not self._was_obscured_by_desktop:
                self._was_obscured_by_desktop = True
                self.hide_widget()
        else:
            self._was_obscured_by_desktop = False

    def _poll_queue(self) -> None:
        if self._closing:
            return
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "status":
                    self._status_state = str(payload)
                    self._update_status_dot()
                    if self._snapshot is None:
                        self._footer_left.configure(text="Veriler güncelleniyor...")
                elif kind == "data" and isinstance(payload, MarketSnapshot):
                    self._snapshot = payload
                    self._last_error = ""
                    self._status_state = "ok"
                    self._update_status_dot()
                    self._render_quotes()
                elif kind == "error":
                    self._last_error = str(payload)
                    self._status_state = "error"
                    self._update_status_dot()
                    if self._snapshot is None:
                        self._footer_left.configure(text="Bağlantı bekleniyor...")
                    else:
                        self._render_quotes()
                elif kind == "tray":
                    self._handle_tray_command(str(payload))
                elif kind == "update_check":
                    manual, result = payload  # type: ignore[misc]
                    self._handle_update_check_result(bool(manual), result)
                elif kind == "update_ready":
                    rel, dl_res = payload  # type: ignore[misc]
                    self._show_update_notification(rel, already_downloaded=True, dl_result=dl_res)
                elif kind == "update_progress":
                    downloaded, total, pct = payload  # type: ignore[misc]
                    if self._progress_dialog is not None and self._progress_dialog.winfo_exists():
                        self._progress_dialog.update_progress(int(downloaded), int(total), float(pct))
                elif kind == "update_download_done":
                    rel, dl_res = payload  # type: ignore[misc]
                    if self._progress_dialog is not None and self._progress_dialog.winfo_exists():
                        self._progress_dialog.show_result(dl_res)
                    elif dl_res.ok:
                        self._show_update_notification(rel, already_downloaded=True, dl_result=dl_res)
        except queue.Empty:
            pass

        self._check_show_desktop_state()

        delay_ms = 140 if self._visible else 300
        if not self._closing:
            self.root.after(delay_ms, self._poll_queue)

    def _handle_tray_command(self, cmd: str) -> None:
        if cmd == "toggle":
            self.toggle_visibility()
        elif cmd == "show":
            self.show_widget()
        elif cmd == "refresh":
            self.request_refresh()
        elif cmd == "toggle_theme":
            self.toggle_theme()
        elif cmd == "toggle_topmost":
            self.toggle_pin_to_desktop()
        elif cmd == "toggle_lock":
            self._cfg.lock_position = not self._cfg.lock_position
            self._apply_theme()
            self._schedule_save()
        elif cmd == "settings":
            self.show_widget()
            self.open_settings()
        elif cmd == "exit":
            self.shutdown()

    # --- Dragging & Smooth Edge/Corner Resizing (Locked When Pinned!) ---

    def _detect_edge(self, rel_x: int, rel_y: int) -> str:
        if self._is_movement_locked():
            return ""
        w = self.root.winfo_width()
        h = self.root.winfo_height()
        near_right = rel_x >= w - RESIZE_EDGE_PX - 6
        near_bottom = rel_y >= h - RESIZE_EDGE_PX - 6
        if near_right and near_bottom:
            return "se"
        if rel_x >= w - RESIZE_EDGE_PX:
            return "e"
        if rel_y >= h - RESIZE_EDGE_PX:
            return "s"
        return ""

    def _on_pointer_hover(self, _event: tk.Event) -> None:
        if self._drag_mode:
            return
        if self._is_movement_locked():
            try:
                if str(self._main_frame.cget("cursor")) != "":
                    self._main_frame.configure(cursor="")
            except Exception:
                pass
            return
        rel_x = self.root.winfo_pointerx() - self.root.winfo_rootx()
        rel_y = self.root.winfo_pointery() - self.root.winfo_rooty()
        edge = self._detect_edge(rel_x, rel_y)
        cursor_map = {"se": "size_nw_se", "e": "size_we", "s": "size_ns", "": ""}
        desired = cursor_map[edge]
        try:
            if str(self._main_frame.cget("cursor")) != desired:
                self._main_frame.configure(cursor=desired)
        except Exception:
            pass

    def _on_pointer_down(self, event: tk.Event) -> None:
        self._tooltips.hide()
        if event.widget is self._scroll_track:
            self._drag_mode = ""
            return
        if any(event.widget is b.canvas for b in self._icon_buttons.values()):
            self._drag_mode = ""
            return
        if self._is_movement_locked():
            self._drag_mode = ""
            return

        ptr_x = self.root.winfo_pointerx()
        ptr_y = self.root.winfo_pointery()
        rel_x = ptr_x - self.root.winfo_rootx()
        rel_y = ptr_y - self.root.winfo_rooty()

        edge = "se" if event.widget is self._resize_grip else self._detect_edge(rel_x, rel_y)
        self._drag_mode = edge if edge else "move"
        self._start_ptr_x = ptr_x
        self._start_ptr_y = ptr_y
        self._start_win_x = self.root.winfo_x()
        self._start_win_y = self.root.winfo_y()
        self._start_win_w = self.root.winfo_width()
        self._start_win_h = self.root.winfo_height()

    def _on_pointer_move(self, _event: tk.Event) -> None:
        if not self._drag_mode or self._is_movement_locked():
            return
        dx = self.root.winfo_pointerx() - self._start_ptr_x
        dy = self.root.winfo_pointery() - self._start_ptr_y

        if self._drag_mode == "move":
            new_x = self._start_win_x + dx
            new_y = self._start_win_y + dy
            self._cfg.x = new_x
            self._cfg.y = new_y
            self.root.geometry(f"+{new_x}+{new_y}")
        else:
            new_w = self._start_win_w
            new_h = self._start_win_h
            if "e" in self._drag_mode:
                new_w = max(MIN_WIDTH, min(MAX_WIDTH, self._start_win_w + dx))
            if "s" in self._drag_mode:
                new_h = max(MIN_HEIGHT, min(MAX_HEIGHT, self._start_win_h + dy))
            if new_w != self._cfg.width or new_h != self._cfg.height:
                self._cfg.width = new_w
                self._cfg.height = new_h
                self.root.geometry(f"{new_w}x{new_h}+{self._start_win_x}+{self._start_win_y}")
                self._apply_theme()

    def _on_pointer_up(self, _event: tk.Event) -> None:
        if self._drag_mode:
            was_resize = self._drag_mode != "move"
            self._drag_mode = ""
            if was_resize:
                self._apply_native_chrome(update_region=True)
            self._schedule_save()

    # --- Context Menu ---

    def _show_context_menu(self, event: tk.Event) -> None:
        self._tooltips.hide()
        p = self._cfg.active_palette()
        menu = tk.Menu(
            self.root,
            tearoff=0,
            bg=p["surface"],
            fg=p["text"],
            activebackground=p["accent"],
            activeforeground="#111215" if self._cfg.theme_mode == "dark" else "#FFFFFF",
            bd=1,
            relief="flat",
            font=(self._fonts.ui_regular, 9),
        )
        theme_text = "Açık Temaya Geç" if self._cfg.theme_mode == "dark" else "Koyu Temaya Geç"
        menu.add_command(label=theme_text, command=self.toggle_theme)
        menu.add_command(label="Ayarlar ve Renk Paleti...", command=self.open_settings)
        menu.add_command(label="Güncellemeleri Kontrol Et", command=self.check_updates_manual)
        menu.add_command(label="Şimdi Yenile", command=self.request_refresh)
        menu.add_separator()

        pin_var = tk.BooleanVar(value=self._cfg.pin_to_desktop)
        lock_var = tk.BooleanVar(value=self._cfg.lock_position)
        blur_var = tk.BooleanVar(value=self._cfg.blur_enabled)
        menu.add_checkbutton(
            label="Masaüstüne Sabitle (En Altta)",
            variable=pin_var,
            command=self.toggle_pin_to_desktop,
        )
        menu.add_checkbutton(
            label="Konumu Kilitle",
            variable=lock_var,
            command=lambda: self._handle_tray_command("toggle_lock"),
        )
        menu.add_checkbutton(
            label="Bulanık Cam Efekti (Blur)",
            variable=blur_var,
            command=self.toggle_blur,
        )

        monitors = get_monitors()
        if monitors:
            mon_menu = tk.Menu(
                menu,
                tearoff=0,
                bg=p["surface"],
                fg=p["text"],
                activebackground=p["accent"],
                activeforeground="#111215" if self._cfg.theme_mode == "dark" else "#FFFFFF",
                font=(self._fonts.ui_regular, 9),
            )
            for mon in monitors:
                mon_menu.add_command(
                    label=mon.label,
                    command=lambda m=mon: self.move_to_monitor(m, "top_right"),
                )
            menu.add_cascade(label="Ekrana Taşı", menu=mon_menu)

        menu.add_separator()
        hk = f" ({self._cfg.hotkey})" if self._cfg.hotkey != "Kapalı" else ""
        menu.add_command(label=f"Sistem Tepsisine Gizle{hk}", command=self.hide_widget)
        menu.add_command(label="Çıkış", command=self.shutdown)

        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    # --- Public Actions ---

    def show_widget(self) -> None:
        self._visible = True
        self._was_obscured_by_desktop = False
        self.root.deiconify()
        self.root.update_idletasks()
        hwnd = self._get_native_hwnd()
        if self._cfg.pin_to_desktop:
            restore_and_raise_window(hwnd, topmost=False, activate=False)
            if not is_desktop_foreground():
                send_window_to_bottom(hwnd)
        else:
            restore_and_raise_window(hwnd, topmost=self._cfg.always_on_top, activate=True)
            self.root.lift()
        self._apply_native_chrome(update_region=True)

    def hide_widget(self) -> None:
        self._tooltips.hide()
        self._visible = False
        self.root.withdraw()

    def toggle_visibility(self) -> None:
        hwnd = self._get_native_hwnd()
        if self._visible and not is_window_obscured_by_show_desktop(hwnd):
            self.hide_widget()
        else:
            self.show_widget()

    def toggle_theme(self) -> None:
        self._cfg.theme_mode = "light" if self._cfg.theme_mode == "dark" else "dark"
        self._apply_theme()
        self._schedule_save()

    def toggle_pin_to_desktop(self) -> None:
        """Pin to Desktop (always at HWND_BOTTOM behind other apps, locked, survives Win+D)."""
        self._cfg.pin_to_desktop = not self._cfg.pin_to_desktop
        if self._cfg.pin_to_desktop:
            self._cfg.always_on_top = False
        self._drag_mode = ""
        self._apply_theme()
        hwnd = self._get_native_hwnd()
        if self._cfg.pin_to_desktop:
            if not is_desktop_foreground():
                send_window_to_bottom(hwnd)
        else:
            restore_and_raise_window(hwnd, topmost=False, activate=False)
        self._schedule_save()

    def toggle_topmost(self) -> None:
        self.toggle_pin_to_desktop()

    def toggle_blur(self) -> None:
        self._cfg.blur_enabled = not self._cfg.blur_enabled
        self._apply_native_chrome(update_region=False)
        self._schedule_save()

    def request_refresh(self) -> None:
        self._poller.request_refresh()

    def move_to_monitor(self, mon: MonitorInfo, corner: str = "top_right") -> None:
        margin = 20
        w, h = self._cfg.width, self._cfg.height
        if corner == "top_left":
            x = mon.work_left + margin
            y = mon.work_top + margin
        elif corner == "bottom_left":
            x = mon.work_left + margin
            y = max(mon.work_top, mon.work_bottom - h - margin)
        elif corner == "bottom_right":
            x = max(mon.work_left, mon.work_right - w - margin)
            y = max(mon.work_top, mon.work_bottom - h - margin)
        else:
            x = max(mon.work_left, mon.work_right - w - margin)
            y = mon.work_top + margin

        self._cfg.x, self._cfg.y = x, y
        self.root.geometry(f"{w}x{h}+{x}+{y}")
        self.show_widget()
        self._schedule_save()

    def open_settings(self) -> None:
        self._tooltips.hide()
        if self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.lift()
            self._settings_win.focus_force()
            return

        self._settings_win = SettingsDialog(
            parent=self.root,
            config=self._cfg,
            entry_script=self._entry_script,
            on_apply=self._on_settings_applied,
            on_move_to_monitor=self.move_to_monitor,
            on_hotkey_changed=self._tray.update_hotkey,
            on_check_updates=self.check_updates_manual,
        )

    # --- Update Flow Handlers ---

    def check_updates_manual(self) -> None:
        self._updater.check_async(manual=True)

    def _handle_update_check_result(self, manual: bool, result: UpdateCheckResult) -> None:
        settings_open = self._settings_win is not None and self._settings_win.winfo_exists()
        if result.status == "update_available" and result.release is not None:
            if settings_open:
                self._settings_win.set_update_status(
                    f"Yeni sürüm bulundu: v{result.release.version}", tone="up"
                )
            self._show_update_notification(result.release, already_downloaded=False)
        elif result.status == "up_to_date":
            if manual and settings_open:
                self._settings_win.set_update_status(
                    f"Uygulama güncel (v{result.current_version}).", tone="up"
                )
        elif result.status == "not_configured":
            if manual and settings_open:
                self._settings_win.set_update_status(result.error_message, tone="accent")
        else:
            if manual and settings_open:
                self._settings_win.set_update_status(result.error_message, tone="down")

    def _show_update_notification(
        self,
        release: ReleaseInfo,
        already_downloaded: bool = False,
        dl_result: DownloadResult | None = None,
    ) -> None:
        if self._update_dialog is not None and self._update_dialog.winfo_exists():
            self._update_dialog.lift()
            return

        def _on_primary() -> None:
            if already_downloaded and dl_result is not None and dl_result.ok:
                self._confirm_and_install_update(dl_result)
            else:
                self._start_update_download(release)

        def _on_skip(ver_str: str) -> None:
            self._cfg.updates.skipped_version = ver_str
            self._schedule_save()

        self._update_dialog = UpdateNotificationDialog(
            parent=self.root,
            palette=self._cfg.active_palette(),
            theme_mode=self._cfg.theme_mode,
            current_version=get_current_version(),
            release=release,
            already_downloaded=already_downloaded,
            on_primary_action=_on_primary,
            on_later=None,
            on_skip=_on_skip,
        )

    def _start_update_download(self, release: ReleaseInfo) -> None:
        if self._progress_dialog is not None and self._progress_dialog.winfo_exists():
            self._progress_dialog.lift()
            return

        self._progress_dialog = UpdateProgressDialog(
            parent=self.root,
            palette=self._cfg.active_palette(),
            theme_mode=self._cfg.theme_mode,
            release=release,
            on_cancel=self._updater.cancel_download,
            on_confirm_install=self._confirm_and_install_update,
        )
        self._updater.download_async(release)

    def _confirm_and_install_update(self, download_result: DownloadResult) -> None:
        res = self._updater.install_verified_update(download_result)
        if res.ok:
            # Close FinanceTracker cleanly so detached Inno Setup helper can upgrade it
            self.shutdown()
            return

        if self._progress_dialog is not None and self._progress_dialog.winfo_exists():
            self._progress_dialog.show_install_error(res.error_message)
        elif self._settings_win is not None and self._settings_win.winfo_exists():
            self._settings_win.set_update_status(res.error_message, tone="down")

    def _on_settings_applied(self, rebuild_rows: bool = False) -> None:
        self._poller.set_options(
            interval_seconds=self._cfg.refresh_seconds,
            data_source=self._cfg.data_source,
            selected_codes=self._cfg.selected_codes,
        )
        if rebuild_rows:
            self._rebuild_rows()
        else:
            self._apply_theme()
        self._apply_native_chrome(update_region=True)
        self._schedule_save()

    def _schedule_save(self) -> None:
        if self._save_timer_id is not None:
            try:
                self.root.after_cancel(self._save_timer_id)
            except Exception:
                pass
        self._save_timer_id = self.root.after(400, self._flush_save)

    def _flush_save(self) -> None:
        self._save_timer_id = None
        save_config(self._cfg)

    def run(self) -> None:
        self.root.mainloop()

    def shutdown(self) -> None:
        if self._closing:
            return
        self._closing = True
        self._tooltips.hide()
        save_config(self._cfg)
        self._poller.stop()
        self._updater.stop()
        self._tray.stop()
        for win in (self._settings_win, self._update_dialog, self._progress_dialog):
            if win is not None and win.winfo_exists():
                try:
                    win.destroy()
                except Exception:
                    pass
        try:
            self.root.quit()
            self.root.destroy()
        except Exception:
            pass
