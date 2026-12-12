"""Minimalist Settings & Color Palette dialog (lazy-created, destroyed on close)."""

from __future__ import annotations

import tkinter as tk
from pathlib import Path
from tkinter import colorchooser

from config.version import APP_VERSION, GITHUB_OWNER, GITHUB_REPO, is_repo_configured

from .config import AppConfig
from .constants import (
    APP_ICON_PATH,
    APP_NAME,
    DATA_SOURCE_OPTIONS,
    HOTKEY_OPTIONS,
    INSTRUMENT_MAP,
    INSTRUMENTS,
    MAX_ALPHA,
    MAX_FONT_SIZE,
    MIN_ALPHA,
    MIN_FONT_SIZE,
)
from .themes import (
    DEFAULT_DARK_PALETTE,
    DEFAULT_LIGHT_PALETTE,
    PALETTE_KEYS,
    PRESET_PALETTES,
    blend_hex,
    is_valid_hex_color,
)
from .win_native import MonitorInfo, get_monitors, is_autostart_enabled, set_autostart

REFRESH_CHOICES: tuple[tuple[str, int], ...] = (
    ("15 saniye", 15),
    ("30 saniye", 30),
    ("60 saniye", 60),
    ("2 dakika", 120),
    ("5 dakika", 300),
)


class SettingsDialog(tk.Toplevel):
    """Flat, calm settings window with live preview on the desktop widget."""

    def __init__(
        self,
        parent: tk.Tk,
        config: AppConfig,
        entry_script: Path,
        on_apply,
        on_move_to_monitor,
        on_hotkey_changed,
        on_check_updates=None,
    ) -> None:
        super().__init__(parent)
        self._cfg = config
        self._entry_script = entry_script
        self._on_apply = on_apply
        self._on_move_to_monitor = on_move_to_monitor
        self._on_hotkey_changed = on_hotkey_changed
        self._on_check_updates = on_check_updates

        self._active_tab = "appearance"
        self._monitors: list[MonitorInfo] = get_monitors()
        self._swatch_buttons: dict[str, tk.Button] = {}
        self._hex_vars: dict[str, tk.StringVar] = {}
        self._tab_buttons: dict[str, tk.Button] = {}
        self._tab_frames: dict[str, tk.Frame] = {}

        self.title(f"{APP_NAME} — Ayarlar ve Renk Paleti")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        if APP_ICON_PATH.exists():
            try:
                self.iconbitmap(str(APP_ICON_PATH))
            except Exception:
                pass
        self.protocol("WM_DELETE_WINDOW", self.destroy)

        self._build_ui()
        self._apply_dialog_theme()
        self._center_near_parent(parent)

    def _center_near_parent(self, parent: tk.Tk) -> None:
        self.update_idletasks()
        w, h = 505, 550
        try:
            px = parent.winfo_x()
            py = parent.winfo_y()
            pw = parent.winfo_width()
            x = px - w - 14
            if x < 20:
                x = px + pw + 14
            y = max(30, py)
        except Exception:
            x, y = 120, 120
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _p(self) -> dict[str, str]:
        return self._cfg.active_palette()

    def _build_ui(self) -> None:
        self._root_frame = tk.Frame(self, padx=16, pady=14)
        self._root_frame.pack(fill="both", expand=True)

        # Header
        self._header_lbl = tk.Label(
            self._root_frame,
            text="Ayarlar",
            font=("Segoe UI Semibold", 13),
            anchor="w",
        )
        self._header_lbl.pack(fill="x", pady=(0, 10))

        # Flat tab bar
        self._tab_bar = tk.Frame(self._root_frame)
        self._tab_bar.pack(fill="x", pady=(0, 12))

        tabs = (
            ("appearance", "Tema & Renkler"),
            ("instruments", "Kurlar"),
            ("system", "Sistem & Ekran"),
            ("updates", "Güncellemeler"),
        )
        for key, title in tabs:
            btn = tk.Button(
                self._tab_bar,
                text=title,
                font=("Segoe UI", 9),
                relief="flat",
                bd=0,
                padx=12,
                pady=6,
                cursor="hand2",
                command=lambda k=key: self._select_tab(k),
            )
            btn.pack(side="left", padx=(0, 6))
            self._tab_buttons[key] = btn

        # Tab content container
        self._content_host = tk.Frame(self._root_frame)
        self._content_host.pack(fill="both", expand=True)

        self._tab_frames["appearance"] = self._build_appearance_tab(self._content_host)
        self._tab_frames["instruments"] = self._build_instruments_tab(self._content_host)
        self._tab_frames["system"] = self._build_system_tab(self._content_host)
        self._tab_frames["updates"] = self._build_updates_tab(self._content_host)

        # Footer close bar
        self._footer = tk.Frame(self._root_frame)
        self._footer.pack(fill="x", pady=(10, 0))
        self._hint_lbl = tk.Label(
            self._footer,
            text=f"{APP_NAME} v{APP_VERSION}  ·  Değişiklikler anında kaydedilir.",
            font=("Segoe UI", 8),
            anchor="w",
        )
        self._hint_lbl.pack(side="left")
        self._close_btn = tk.Button(
            self._footer,
            text="Kapat",
            font=("Segoe UI Semibold", 9),
            relief="flat",
            bd=0,
            padx=16,
            pady=5,
            cursor="hand2",
            command=self.destroy,
        )
        self._close_btn.pack(side="right")

        self._select_tab("appearance")

    def _select_tab(self, tab_key: str) -> None:
        self._active_tab = tab_key
        for k, frame in self._tab_frames.items():
            if k == tab_key:
                frame.pack(fill="both", expand=True)
            else:
                frame.pack_forget()
        self._style_tabs()

    def _style_tabs(self) -> None:
        p = self._p()
        for k, btn in self._tab_buttons.items():
            if k == self._active_tab:
                btn.configure(
                    bg=p["accent"],
                    fg="#141518" if self._cfg.theme_mode == "dark" else "#FFFFFF",
                    activebackground=p["accent"],
                    activeforeground="#141518" if self._cfg.theme_mode == "dark" else "#FFFFFF",
                )
            else:
                btn.configure(
                    bg=p["surface"],
                    fg=p["muted"],
                    activebackground=p["border"],
                    activeforeground=p["text"],
                )

    # --- Tab 1: Appearance & Color Palette ---

    def _build_appearance_tab(self, parent: tk.Frame) -> tk.Frame:
        frame = tk.Frame(parent)

        # Light / Dark mode toggle
        mode_row = tk.Frame(frame)
        mode_row.pack(fill="x", pady=(0, 10))
        tk.Label(mode_row, text="Tema Modu", font=("Segoe UI Semibold", 9)).pack(side="left")
        self._dark_btn = tk.Button(
            mode_row,
            text="Koyu Tema",
            font=("Segoe UI", 9),
            relief="flat",
            bd=0,
            padx=12,
            pady=4,
            cursor="hand2",
            command=lambda: self._switch_theme_mode("dark"),
        )
        self._dark_btn.pack(side="right", padx=(6, 0))
        self._light_btn = tk.Button(
            mode_row,
            text="Açık Tema",
            font=("Segoe UI", 9),
            relief="flat",
            bd=0,
            padx=12,
            pady=4,
            cursor="hand2",
            command=lambda: self._switch_theme_mode("light"),
        )
        self._light_btn.pack(side="right")

        # Curated minimal presets
        tk.Label(frame, text="Hazır Minimal Paletler", font=("Segoe UI Semibold", 9), anchor="w").pack(
            fill="x", pady=(2, 5)
        )
        preset_grid = tk.Frame(frame)
        preset_grid.pack(fill="x", pady=(0, 10))
        self._preset_buttons: list[tuple[str, tk.Button]] = []
        for idx, (preset_key, meta) in enumerate(PRESET_PALETTES.items()):
            colors = meta["colors"]
            assert isinstance(colors, dict)
            btn = tk.Button(
                preset_grid,
                text=f"● {meta['label']}",
                font=("Segoe UI", 8),
                relief="flat",
                bd=1,
                padx=8,
                pady=4,
                bg=str(colors["bg"]),
                fg=str(colors["text"]),
                activebackground=str(colors["surface"]),
                activeforeground=str(colors["text"]),
                highlightthickness=1,
                highlightbackground=str(colors["border"]),
                cursor="hand2",
                command=lambda k=preset_key: self._apply_preset(k),
            )
            btn.grid(row=idx // 4, column=idx % 4, sticky="ew", padx=3, pady=3)
            preset_grid.columnconfigure(idx % 4, weight=1)
            self._preset_buttons.append((preset_key, btn))

        # Custom Color Palette Editor
        pal_head = tk.Frame(frame)
        pal_head.pack(fill="x", pady=(4, 5))
        tk.Label(pal_head, text="Özel Renk Paleti", font=("Segoe UI Semibold", 9)).pack(side="left")
        self._reset_pal_btn = tk.Button(
            pal_head,
            text="Varsayılana Sıfırla",
            font=("Segoe UI", 8),
            relief="flat",
            bd=0,
            padx=8,
            pady=2,
            cursor="hand2",
            command=self._reset_current_palette,
        )
        self._reset_pal_btn.pack(side="right")

        pal_grid = tk.Frame(frame)
        pal_grid.pack(fill="x", pady=(0, 10))
        for idx, (key, label) in enumerate(PALETTE_KEYS):
            col = idx % 2
            row = idx // 2
            cell = tk.Frame(pal_grid, padx=4, pady=3)
            cell.grid(row=row, column=col, sticky="ew")
            pal_grid.columnconfigure(col, weight=1)

            swatch = tk.Button(
                cell,
                width=3,
                height=1,
                relief="flat",
                bd=1,
                cursor="hand2",
                command=lambda k=key, lbl=label: self._pick_color(k, lbl),
            )
            swatch.pack(side="left", padx=(0, 6))
            self._swatch_buttons[key] = swatch

            tk.Label(cell, text=label, font=("Segoe UI", 8), anchor="w").pack(side="left", fill="x", expand=True)

            var = tk.StringVar(value=self._p()[key])
            entry = tk.Entry(
                cell,
                textvariable=var,
                width=8,
                font=("Consolas", 8),
                relief="flat",
                bd=1,
                justify="center",
            )
            entry.pack(side="right")
            entry.bind("<Return>", lambda _e, k=key: self._apply_hex_entry(k))
            entry.bind("<FocusOut>", lambda _e, k=key: self._apply_hex_entry(k))
            self._hex_vars[key] = var

        # Opacity & Typography controls
        tk.Label(frame, text="Görünüm İnce Ayarları", font=("Segoe UI Semibold", 9), anchor="w").pack(
            fill="x", pady=(4, 4)
        )

        alpha_row = tk.Frame(frame)
        alpha_row.pack(fill="x", pady=2)
        self._alpha_lbl = tk.Label(
            alpha_row, text=f"Saydamlık: %{round(self._cfg.alpha * 100)}", font=("Segoe UI", 8), width=16, anchor="w"
        )
        self._alpha_lbl.pack(side="left")
        self._alpha_var = tk.DoubleVar(value=self._cfg.alpha)
        self._alpha_scale = tk.Scale(
            alpha_row,
            from_=MIN_ALPHA,
            to=MAX_ALPHA,
            resolution=0.01,
            orient="horizontal",
            showvalue=False,
            variable=self._alpha_var,
            highlightthickness=0,
            bd=0,
            sliderlength=14,
            command=self._on_alpha_slide,
        )
        self._alpha_scale.pack(side="right", fill="x", expand=True)

        checks_row = tk.Frame(frame)
        checks_row.pack(fill="x", pady=(6, 0))
        self._blur_var = tk.BooleanVar(value=self._cfg.blur_enabled)
        self._show_change_var = tk.BooleanVar(value=self._cfg.show_change)
        self._compact_var = tk.BooleanVar(value=self._cfg.compact_rows)

        tk.Checkbutton(
            checks_row,
            text="Bulanık cam arka plan (Windows Acrylic Blur)",
            variable=self._blur_var,
            font=("Segoe UI", 8),
            command=self._on_display_flags_changed,
            anchor="w",
        ).pack(fill="x")
        tk.Checkbutton(
            checks_row,
            text="Değişim (%) sütununu göster",
            variable=self._show_change_var,
            font=("Segoe UI", 8),
            command=self._on_display_flags_changed,
            anchor="w",
        ).pack(fill="x")
        tk.Checkbutton(
            checks_row,
            text="Kompakt satır aralığı",
            variable=self._compact_var,
            font=("Segoe UI", 8),
            command=self._on_display_flags_changed,
            anchor="w",
        ).pack(fill="x")

        return frame

    def _refresh_palette_controls(self) -> None:
        p = self._p()
        for key, _ in PALETTE_KEYS:
            color = p[key]
            if key in self._swatch_buttons:
                self._swatch_buttons[key].configure(bg=color, activebackground=color)
            if key in self._hex_vars:
                self._hex_vars[key].set(color)

        is_dark = self._cfg.theme_mode == "dark"
        self._dark_btn.configure(
            bg=p["accent"] if is_dark else p["surface"],
            fg="#141518" if is_dark else p["muted"],
        )
        self._light_btn.configure(
            bg=p["accent"] if not is_dark else p["surface"],
            fg="#FFFFFF" if not is_dark else p["muted"],
        )

    def _switch_theme_mode(self, mode: str) -> None:
        if mode not in ("dark", "light"):
            return
        self._cfg.theme_mode = mode
        self._on_apply(rebuild_rows=False)
        self._apply_dialog_theme()

    def _apply_preset(self, preset_key: str) -> None:
        meta = PRESET_PALETTES.get(preset_key)
        if not meta:
            return
        mode = str(meta["mode"])
        colors = dict(meta["colors"])  # type: ignore[arg-type]
        self._cfg.theme_mode = mode
        self._cfg.set_active_palette(colors)
        self._on_apply(rebuild_rows=False)
        self._apply_dialog_theme()

    def _reset_current_palette(self) -> None:
        default = DEFAULT_LIGHT_PALETTE if self._cfg.theme_mode == "light" else DEFAULT_DARK_PALETTE
        self._cfg.set_active_palette(dict(default))
        self._on_apply(rebuild_rows=False)
        self._apply_dialog_theme()

    def _pick_color(self, key: str, label: str) -> None:
        current = self._p()[key]
        result = colorchooser.askcolor(color=current, title=f"Renk Seç — {label}", parent=self)
        if result and result[1] and is_valid_hex_color(result[1]):
            updated = dict(self._p())
            updated[key] = result[1].upper()
            self._cfg.set_active_palette(updated)
            self._on_apply(rebuild_rows=False)
            self._apply_dialog_theme()

    def _apply_hex_entry(self, key: str) -> None:
        val = self._hex_vars[key].get().strip()
        if not val.startswith("#") and len(val) == 6:
            val = "#" + val
        if is_valid_hex_color(val):
            updated = dict(self._p())
            updated[key] = val.upper()
            self._cfg.set_active_palette(updated)
            self._on_apply(rebuild_rows=False)
            self._apply_dialog_theme()
        else:
            self._hex_vars[key].set(self._p()[key])

    def _on_alpha_slide(self, _val: str) -> None:
        val = round(float(self._alpha_var.get()), 2)
        self._cfg.alpha = max(MIN_ALPHA, min(MAX_ALPHA, val))
        self._alpha_lbl.configure(text=f"Saydamlık: %{round(self._cfg.alpha * 100)}")
        self._on_apply(rebuild_rows=False)

    def _on_display_flags_changed(self) -> None:
        self._cfg.blur_enabled = bool(self._blur_var.get())
        self._cfg.auto_font_scale = True
        self._cfg.corner_radius = 10
        self._cfg.show_change = bool(self._show_change_var.get())
        self._cfg.compact_rows = bool(self._compact_var.get())
        self._on_apply(rebuild_rows=True)

    # --- Tab 2: Instruments ---

    def _build_instruments_tab(self, parent: tk.Frame) -> tk.Frame:
        frame = tk.Frame(parent)

        tk.Label(
            frame,
            text="Masaüstünde gösterilecek kurları seçin ve sırasını düzenleyin:",
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x", pady=(0, 8))

        cols = tk.Frame(frame)
        cols.pack(fill="both", expand=True)
        cols.columnconfigure(0, weight=56, uniform="inst_cols")
        cols.columnconfigure(1, weight=44, uniform="inst_cols")
        cols.rowconfigure(0, weight=1)

        # Left column: scrollable checkboxes (explicit small canvas width prevents overflow)
        left_box = tk.Frame(cols)
        left_box.grid(row=0, column=0, sticky="nsew", padx=(0, 10))

        tk.Label(left_box, text="Tüm Varlıklar", font=("Segoe UI Semibold", 9), anchor="w").pack(fill="x")

        list_wrap = tk.Frame(left_box)
        list_wrap.pack(fill="both", expand=True, pady=(4, 0))

        self._inst_canvas = tk.Canvas(list_wrap, width=10, highlightthickness=0, bd=0)
        scrollbar = tk.Scrollbar(list_wrap, orient="vertical", command=self._inst_canvas.yview)
        self._inst_inner = tk.Frame(self._inst_canvas)
        self._inst_inner.bind(
            "<Configure>",
            lambda _e: self._inst_canvas.configure(scrollregion=self._inst_canvas.bbox("all")),
        )
        self._inst_canvas.create_window((0, 0), window=self._inst_inner, anchor="nw")
        self._inst_canvas.configure(yscrollcommand=scrollbar.set)
        self._inst_canvas.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")

        def _on_wheel(event: tk.Event) -> None:
            if event.delta:
                self._inst_canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        self._inst_canvas.bind("<MouseWheel>", _on_wheel)
        self._inst_inner.bind("<MouseWheel>", _on_wheel)

        self._inst_vars: dict[str, tk.BooleanVar] = {}
        current_cat = ""
        for inst in INSTRUMENTS:
            if inst.category != current_cat:
                current_cat = inst.category
                cat_lbl = tk.Label(
                    self._inst_inner,
                    text=current_cat.upper(),
                    font=("Segoe UI Semibold", 7),
                    anchor="w",
                )
                cat_lbl.pack(fill="x", pady=(6, 2))
                cat_lbl.bind("<MouseWheel>", _on_wheel)
            var = tk.BooleanVar(value=inst.code in self._cfg.selected_codes)
            self._inst_vars[inst.code] = var
            cb = tk.Checkbutton(
                self._inst_inner,
                text=f"{inst.name} ({inst.short})",
                variable=var,
                font=("Segoe UI", 8),
                anchor="w",
                command=lambda c=inst.code: self._toggle_instrument(c),
            )
            cb.pack(fill="x")
            cb.bind("<MouseWheel>", _on_wheel)

        # Right column: selected order list + Up/Down (fits cleanly inside dialog)
        right_box = tk.Frame(cols)
        right_box.grid(row=0, column=1, sticky="nsew")
        self._right_order_box = right_box

        tk.Label(right_box, text="Görünüm Sırası", font=("Segoe UI Semibold", 9), anchor="w").pack(fill="x")

        self._order_list = tk.Listbox(
            right_box,
            font=("Segoe UI", 8),
            activestyle="none",
            relief="flat",
            bd=1,
            highlightthickness=1,
            exportselection=False,
        )
        self._order_list.pack(fill="both", expand=True, pady=(4, 6))

        btn_row = tk.Frame(right_box)
        btn_row.pack(fill="x")
        self._up_btn = tk.Button(
            btn_row,
            text="▲ Yukarı",
            font=("Segoe UI", 8),
            relief="flat",
            bd=0,
            pady=4,
            cursor="hand2",
            command=lambda: self._move_selected(-1),
        )
        self._up_btn.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self._down_btn = tk.Button(
            btn_row,
            text="▼ Aşağı",
            font=("Segoe UI", 8),
            relief="flat",
            bd=0,
            pady=4,
            cursor="hand2",
            command=lambda: self._move_selected(1),
        )
        self._down_btn.pack(side="right", fill="x", expand=True, padx=(3, 0))

        self._sync_order_listbox()
        return frame

    def _sync_order_listbox(self, select_idx: int | None = None) -> None:
        self._order_list.delete(0, "end")
        for code in self._cfg.selected_codes:
            inst = INSTRUMENT_MAP.get(code)
            if inst:
                self._order_list.insert("end", inst.name)
        if select_idx is not None and 0 <= select_idx < len(self._cfg.selected_codes):
            self._order_list.selection_set(select_idx)

    def _toggle_instrument(self, code: str) -> None:
        want = bool(self._inst_vars[code].get())
        if want and code not in self._cfg.selected_codes:
            self._cfg.selected_codes.append(code)
        elif not want and code in self._cfg.selected_codes:
            if len(self._cfg.selected_codes) <= 1:
                # Keep at least 1 instrument visible
                self._inst_vars[code].set(True)
                return
            self._cfg.selected_codes.remove(code)
        self._sync_order_listbox()
        self._on_apply(rebuild_rows=True)

    def _move_selected(self, delta: int) -> None:
        sel = self._order_list.curselection()
        if not sel:
            return
        idx = int(sel[0])
        new_idx = idx + delta
        if 0 <= new_idx < len(self._cfg.selected_codes):
            codes = self._cfg.selected_codes
            codes[idx], codes[new_idx] = codes[new_idx], codes[idx]
            self._sync_order_listbox(select_idx=new_idx)
            self._on_apply(rebuild_rows=True)

    # --- Tab 3: System & Multi-Monitor ---

    def _build_system_tab(self, parent: tk.Frame) -> tk.Frame:
        frame = tk.Frame(parent)

        tk.Label(frame, text="Sistem ve Davranış", font=("Segoe UI Semibold", 9), anchor="w").pack(
            fill="x", pady=(0, 4)
        )

        self._autostart_var = tk.BooleanVar(value=is_autostart_enabled())
        self._pin_desktop_var = tk.BooleanVar(value=self._cfg.pin_to_desktop)
        self._lock_var = tk.BooleanVar(value=self._cfg.lock_position)
        self._start_hidden_var = tk.BooleanVar(value=self._cfg.start_hidden)

        tk.Checkbutton(
            frame,
            text="Windows açıldığında otomatik başlat",
            variable=self._autostart_var,
            font=("Segoe UI", 9),
            anchor="w",
            command=self._toggle_autostart,
        ).pack(fill="x", pady=1)

        self._autostart_status = tk.Label(frame, text="", font=("Segoe UI", 8), anchor="w")
        self._autostart_status.pack(fill="x", padx=(20, 0), pady=(0, 4))

        tk.Checkbutton(
            frame,
            text="Masaüstüne sabitle (daima en altta kalsın ve hareket kilitlensin)",
            variable=self._pin_desktop_var,
            font=("Segoe UI", 9),
            anchor="w",
            command=self._on_behavior_changed,
        ).pack(fill="x", pady=1)

        tk.Checkbutton(
            frame,
            text="Konumu ve boyutu kilitle (yanlışlıkla taşınmayı önler)",
            variable=self._lock_var,
            font=("Segoe UI", 9),
            anchor="w",
            command=self._on_behavior_changed,
        ).pack(fill="x", pady=1)

        tk.Checkbutton(
            frame,
            text="Sistem tepsisinde gizli başlat",
            variable=self._start_hidden_var,
            font=("Segoe UI", 9),
            anchor="w",
            command=self._on_behavior_changed,
        ).pack(fill="x", pady=1)

        # Data Source selector
        src_row = tk.Frame(frame)
        src_row.pack(fill="x", pady=(10, 4))
        tk.Label(src_row, text="Piyasa Veri Kaynağı", font=("Segoe UI", 9), anchor="w").pack(side="left")
        current_src_label = next(
            (lbl for code, lbl in DATA_SOURCE_OPTIONS if code == self._cfg.data_source),
            DATA_SOURCE_OPTIONS[0][1],
        )
        self._source_var = tk.StringVar(value=current_src_label)
        self._source_menu = tk.OptionMenu(
            src_row,
            self._source_var,
            *[lbl for _, lbl in DATA_SOURCE_OPTIONS],
            command=self._on_source_changed,
        )
        self._source_menu.configure(relief="flat", bd=1, highlightthickness=0, font=("Segoe UI", 8))
        self._source_menu.pack(side="right")

        # Refresh interval
        ref_row = tk.Frame(frame)
        ref_row.pack(fill="x", pady=4)
        tk.Label(ref_row, text="Güncelleme Sıklığı", font=("Segoe UI", 9), anchor="w").pack(side="left")
        current_ref_label = next(
            (lbl for lbl, sec in REFRESH_CHOICES if sec == self._cfg.refresh_seconds),
            "30 saniye",
        )
        self._refresh_var = tk.StringVar(value=current_ref_label)
        self._refresh_menu = tk.OptionMenu(
            ref_row,
            self._refresh_var,
            *[lbl for lbl, _ in REFRESH_CHOICES],
            command=self._on_refresh_changed,
        )
        self._refresh_menu.configure(relief="flat", bd=1, highlightthickness=0, font=("Segoe UI", 8))
        self._refresh_menu.pack(side="right")

        # Global Hotkey
        hk_row = tk.Frame(frame)
        hk_row.pack(fill="x", pady=4)
        tk.Label(hk_row, text="Göster / Gizle Kısayolu", font=("Segoe UI", 9), anchor="w").pack(side="left")
        self._hotkey_var = tk.StringVar(value=self._cfg.hotkey)
        self._hotkey_menu = tk.OptionMenu(
            hk_row,
            self._hotkey_var,
            *[lbl for lbl, _, _ in HOTKEY_OPTIONS],
            command=self._on_hotkey_selected,
        )
        self._hotkey_menu.configure(relief="flat", bd=1, highlightthickness=0, font=("Segoe UI", 8))
        self._hotkey_menu.pack(side="right")

        # Multi-Monitor Placement
        tk.Label(frame, text="Ekran ve Konum Yerleştirme", font=("Segoe UI Semibold", 9), anchor="w").pack(
            fill="x", pady=(14, 4)
        )
        mon_row = tk.Frame(frame)
        mon_row.pack(fill="x", pady=(0, 6))
        tk.Label(mon_row, text="Hedef Ekran", font=("Segoe UI", 9)).pack(side="left")

        mon_labels = [m.label for m in self._monitors]
        self._mon_var = tk.StringVar(value=mon_labels[0] if mon_labels else "Ekran 1")
        self._mon_menu = tk.OptionMenu(mon_row, self._mon_var, *mon_labels)
        self._mon_menu.configure(relief="flat", bd=1, highlightthickness=0, font=("Segoe UI", 8))
        self._mon_menu.pack(side="right")

        snap_grid = tk.Frame(frame)
        snap_grid.pack(fill="x", pady=(2, 8))
        corners = (
            ("Sol Üst", "top_left"),
            ("Sağ Üst", "top_right"),
            ("Sol Alt", "bottom_left"),
            ("Sağ Alt", "bottom_right"),
        )
        self._snap_buttons: list[tk.Button] = []
        for idx, (text, corner_key) in enumerate(corners):
            btn = tk.Button(
                snap_grid,
                text=text,
                font=("Segoe UI", 8),
                relief="flat",
                bd=0,
                pady=5,
                cursor="hand2",
                command=lambda ck=corner_key: self._snap_to_monitor(ck),
            )
            btn.grid(row=idx // 2, column=idx % 2, sticky="ew", padx=3, pady=3)
            snap_grid.columnconfigure(idx % 2, weight=1)
            self._snap_buttons.append(btn)

        info_lbl = tk.Label(
            frame,
            text="İpucu: Widget'ı başlığından sürükleyerek herhangi bir ekrana serbestçe taşıyabilir,\n"
                 "kenarlarından veya sağ alt köşesinden istediğiniz boyuta getirebilirsiniz.",
            font=("Segoe UI", 8),
            justify="left",
            anchor="w",
        )
        info_lbl.pack(fill="x", pady=(8, 0))

        return frame

    def _toggle_autostart(self) -> None:
        want = bool(self._autostart_var.get())
        ok, msg = set_autostart(want, self._entry_script)
        if not ok:
            self._autostart_var.set(is_autostart_enabled())
        p = self._p()
        self._autostart_status.configure(text=msg, fg=p["up"] if ok else p["down"])

    def _on_behavior_changed(self) -> None:
        self._cfg.pin_to_desktop = bool(self._pin_desktop_var.get())
        if self._cfg.pin_to_desktop:
            self._cfg.always_on_top = False
        self._cfg.lock_position = bool(self._lock_var.get())
        self._cfg.start_hidden = bool(self._start_hidden_var.get())
        self._on_apply(rebuild_rows=False)

    def _on_source_changed(self, chosen: str) -> None:
        for code, lbl in DATA_SOURCE_OPTIONS:
            if lbl == chosen:
                self._cfg.data_source = code
                self._on_apply(rebuild_rows=False)
                break

    def _on_refresh_changed(self, chosen: str) -> None:
        for lbl, sec in REFRESH_CHOICES:
            if lbl == chosen:
                self._cfg.refresh_seconds = sec
                self._on_apply(rebuild_rows=False)
                break

    def _on_hotkey_selected(self, chosen: str) -> None:
        self._cfg.hotkey = chosen
        self._on_hotkey_changed(chosen)
        self._on_apply(rebuild_rows=False)

    def _snap_to_monitor(self, corner: str) -> None:
        selected_label = self._mon_var.get()
        mon = next((m for m in self._monitors if m.label == selected_label), self._monitors[0])
        self._on_move_to_monitor(mon, corner)

    # --- Tab 4: Updates & Version Management ---

    def _build_updates_tab(self, parent: tk.Frame) -> tk.Frame:
        frame = tk.Frame(parent)

        tk.Label(frame, text="Sürüm ve Güncelleme Durumu", font=("Segoe UI Semibold", 9), anchor="w").pack(
            fill="x", pady=(0, 6)
        )

        ver_box = tk.Frame(frame, padx=10, pady=8)
        ver_box.pack(fill="x", pady=(0, 10))
        self._ver_box = ver_box

        self._cur_ver_lbl = tk.Label(
            ver_box,
            text=f"Mevcut Sürüm: v{APP_VERSION}",
            font=("Segoe UI Semibold", 9),
            anchor="w",
        )
        self._cur_ver_lbl.pack(side="left")

        self._check_now_btn = tk.Button(
            ver_box,
            text="Güncellemeleri Kontrol Et",
            font=("Segoe UI Semibold", 8),
            relief="flat",
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
            command=self._handle_check_now,
        )
        self._check_now_btn.pack(side="right")

        repo_hint = (
            f"Kaynak: github.com/{GITHUB_OWNER}/{GITHUB_REPO}"
            if is_repo_configured()
            else "GitHub deposu henüz yapılandırılmamış (config/version.py)."
        )
        self._update_status_lbl = tk.Label(
            frame,
            text=repo_hint,
            font=("Segoe UI", 8),
            anchor="w",
            wraplength=450,
            justify="left",
        )
        self._update_status_lbl.pack(fill="x", pady=(0, 12))

        tk.Label(frame, text="Güncelleme Tercihleri", font=("Segoe UI Semibold", 9), anchor="w").pack(
            fill="x", pady=(0, 6)
        )

        u = self._cfg.updates
        self._upd_auto_check_var = tk.BooleanVar(value=u.auto_check)
        self._upd_auto_download_var = tk.BooleanVar(value=u.auto_download)
        self._upd_show_notif_var = tk.BooleanVar(value=u.show_notifications)
        self._upd_beta_var = tk.BooleanVar(value=u.include_beta)

        tk.Checkbutton(
            frame,
            text="Otomatik güncelleme kontrolü (açılışta ve belirli aralıklarla)",
            variable=self._upd_auto_check_var,
            font=("Segoe UI", 9),
            anchor="w",
            command=self._on_update_prefs_changed,
        ).pack(fill="x", pady=2)

        tk.Checkbutton(
            frame,
            text="Yeni sürümleri otomatik indir (kurulum yine onayınızı ister)",
            variable=self._upd_auto_download_var,
            font=("Segoe UI", 9),
            anchor="w",
            command=self._on_update_prefs_changed,
        ).pack(fill="x", pady=2)

        tk.Checkbutton(
            frame,
            text="Güncelleme bildirimlerini göster",
            variable=self._upd_show_notif_var,
            font=("Segoe UI", 9),
            anchor="w",
            command=self._on_update_prefs_changed,
        ).pack(fill="x", pady=2)

        tk.Checkbutton(
            frame,
            text="Beta (ön sürüm) yayınlarını da kontrol et",
            variable=self._upd_beta_var,
            font=("Segoe UI", 9),
            anchor="w",
            command=self._on_update_prefs_changed,
        ).pack(fill="x", pady=2)

        int_row = tk.Frame(frame)
        int_row.pack(fill="x", pady=(10, 6))
        tk.Label(int_row, text="Otomatik Kontrol Aralığı", font=("Segoe UI", 9), anchor="w").pack(side="left")
        interval_opts = (("1 saat", 1), ("6 saat", 6), ("12 saat", 12), ("24 saat", 24))
        self._upd_interval_map = {lbl: hrs for lbl, hrs in interval_opts}
        cur_int_lbl = next((lbl for lbl, h in interval_opts if h == u.check_interval_hours), "6 saat")
        self._upd_interval_var = tk.StringVar(value=cur_int_lbl)
        self._upd_interval_menu = tk.OptionMenu(
            int_row,
            self._upd_interval_var,
            *[lbl for lbl, _ in interval_opts],
            command=self._on_update_interval_changed,
        )
        self._upd_interval_menu.configure(relief="flat", bd=1, highlightthickness=0, font=("Segoe UI", 8))
        self._upd_interval_menu.pack(side="right")

        self._upd_safety_note = tk.Label(
            frame,
            text="Güvenlik: Tüm kurulum dosyaları yalnızca HTTPS üzerinden indirilir ve SHA-256 ile\n"
                 "doğrulanır. Kullanıcı ayarlarınız (%APPDATA%\\FinanceTracker) güncelleme sırasında korunur.",
            font=("Segoe UI", 8),
            justify="left",
            anchor="w",
        )
        self._upd_safety_note.pack(fill="x", pady=(14, 0))

        return frame

    def set_update_status(self, message: str, tone: str = "muted") -> None:
        if not self.winfo_exists():
            return
        p = self._p()
        color = p.get(tone, p["muted"])
        self._update_status_lbl.configure(text=message, fg=color)

    def _handle_check_now(self) -> None:
        self.set_update_status("GitHub Releases kontrol ediliyor...", tone="accent")
        if self._on_check_updates is not None:
            self._on_check_updates()

    def _on_update_prefs_changed(self) -> None:
        u = self._cfg.updates
        u.auto_check = bool(self._upd_auto_check_var.get())
        u.auto_download = bool(self._upd_auto_download_var.get())
        u.show_notifications = bool(self._upd_show_notif_var.get())
        u.include_beta = bool(self._upd_beta_var.get())
        self._on_apply(rebuild_rows=False)

    def _on_update_interval_changed(self, chosen: str) -> None:
        hrs = self._upd_interval_map.get(chosen)
        if hrs:
            self._cfg.updates.check_interval_hours = hrs
            self._on_apply(rebuild_rows=False)

    # --- Theming for the Settings Dialog itself ---

    def _apply_dialog_theme(self) -> None:
        p = self._p()
        bg = p["bg"]
        surf = p["surface"]
        border = p["border"]
        fg = p["text"]
        muted = p["muted"]
        accent = p["accent"]

        self.configure(bg=bg)

        def _recolor(widget: tk.Widget) -> None:
            cls = widget.winfo_class()
            if widget in self._swatch_buttons.values():
                return
            if any(widget is b for _, b in self._preset_buttons):
                return
            if widget in self._tab_buttons.values():
                return
            if widget in (self._dark_btn, self._light_btn):
                return

            if cls == "Frame":
                widget.configure(bg=bg)
            elif cls == "Canvas":
                widget.configure(bg=bg)
            elif cls == "Label":
                if widget is self._autostart_status or widget is self._update_status_lbl:
                    widget.configure(bg=bg)
                elif widget is self._hint_lbl or widget is self._upd_safety_note:
                    widget.configure(bg=bg, fg=muted)
                elif widget is self._cur_ver_lbl:
                    widget.configure(bg=surf, fg=fg)
                else:
                    widget.configure(bg=bg, fg=fg)
            elif cls == "Checkbutton":
                widget.configure(
                    bg=bg,
                    fg=fg,
                    activebackground=bg,
                    activeforeground=fg,
                    selectcolor=surf,
                )
            elif cls == "Entry":
                widget.configure(
                    bg=surf,
                    fg=fg,
                    insertbackground=fg,
                    highlightthickness=1,
                    highlightbackground=border,
                    highlightcolor=accent,
                )
            elif cls == "Scale":
                widget.configure(
                    bg=bg,
                    troughcolor=surf,
                    activebackground=accent,
                )
            elif cls == "Listbox":
                widget.configure(
                    bg=surf,
                    fg=fg,
                    selectbackground=accent,
                    selectforeground="#141518" if self._cfg.theme_mode == "dark" else "#FFFFFF",
                    highlightbackground=border,
                    highlightcolor=accent,
                )
            elif cls == "Menubutton":
                widget.configure(
                    bg=surf,
                    fg=fg,
                    activebackground=blend_hex(surf, border, 0.5),
                    activeforeground=fg,
                )
                try:
                    dropdown = widget["menu"]
                    dropdown.configure(
                        bg=surf,
                        fg=fg,
                        activebackground=accent,
                        activeforeground="#141518" if self._cfg.theme_mode == "dark" else "#FFFFFF",
                    )
                except Exception:
                    pass
            elif cls == "Button":
                widget.configure(
                    bg=surf,
                    fg=fg,
                    activebackground=border,
                    activeforeground=fg,
                )

            for child in widget.winfo_children():
                _recolor(child)

        _recolor(self._root_frame)
        self._ver_box.configure(bg=surf, highlightthickness=1, highlightbackground=border)
        self._cur_ver_lbl.configure(bg=surf, fg=fg)
        self._check_now_btn.configure(
            bg=accent,
            fg="#0B0C0E" if self._cfg.theme_mode == "dark" else "#FFFFFF",
            activebackground=accent,
        )
        self._style_tabs()
        self._refresh_palette_controls()
        self._close_btn.configure(
            bg=accent,
            fg="#141518" if self._cfg.theme_mode == "dark" else "#FFFFFF",
            activebackground=accent,
        )
