"""Modern minimal update notification dialog matching FinanceTracker's active theme."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from config.version import APP_NAME
from finance_tracker.constants import APP_ICON_PATH, LOGO_32_PATH
from finance_tracker.themes import blend_hex
from updater.update_checker import ReleaseInfo
from updater.version_manager import SemanticVersion


def _format_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return ""
    mb = num_bytes / (1024 * 1024)
    if mb >= 1.0:
        return f"{mb:.1f} MB".replace(".", ",")
    kb = num_bytes / 1024
    return f"{kb:.0f} KB"


class UpdateNotificationDialog(tk.Toplevel):
    """Displays new FinanceTracker release notes and lets user download/install or defer."""

    def __init__(
        self,
        parent: tk.Tk,
        palette: dict[str, str],
        theme_mode: str,
        current_version: SemanticVersion,
        release: ReleaseInfo,
        already_downloaded: bool = False,
        on_primary_action: Callable[[], None] | None = None,
        on_later: Callable[[], None] | None = None,
        on_skip: Callable[[str], None] | None = None,
    ) -> None:
        super().__init__(parent)
        self._p = palette
        self._mode = theme_mode
        self._current = current_version
        self._release = release
        self._already_downloaded = already_downloaded
        self._on_primary = on_primary_action
        self._on_later = on_later
        self._on_skip = on_skip
        self._logo_img: tk.PhotoImage | None = None

        self.title(f"{APP_NAME} — Yeni Sürüm Mevcut")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.configure(bg=palette["bg"])
        if APP_ICON_PATH.exists():
            try:
                self.iconbitmap(str(APP_ICON_PATH))
            except Exception:
                pass
        self.protocol("WM_DELETE_WINDOW", self._handle_later)

        self._build_ui()
        self._position_window(parent)

    def _position_window(self, parent: tk.Tk) -> None:
        self.update_idletasks()
        w, h = 440, 410
        scr_w = self.winfo_screenwidth()
        scr_h = self.winfo_screenheight()
        x = max(20, (scr_w - w) // 2)
        y = max(20, (scr_h - h) // 2)
        try:
            px = parent.winfo_x()
            py = parent.winfo_y()
            if 0 <= px < scr_w - 100 and 0 <= py < scr_h - 100:
                x = max(20, min(scr_w - w - 20, px))
                y = max(20, min(scr_h - h - 20, py))
        except Exception:
            pass
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _build_ui(self) -> None:
        p = self._p
        bg = p["bg"]
        surf = p["surface"]
        border = p["border"]
        fg = p["text"]
        muted = p["muted"]
        accent = p["accent"]
        btn_fg = "#0B0C0E" if self._mode == "dark" else "#FFFFFF"

        outer = tk.Frame(self, bg=bg, padx=18, pady=16)
        outer.pack(fill="both", expand=True)

        # Header: Logo + Title + Pre-release badge
        head = tk.Frame(outer, bg=bg)
        head.pack(fill="x", pady=(0, 12))

        if LOGO_32_PATH.exists():
            try:
                self._logo_img = tk.PhotoImage(file=str(LOGO_32_PATH))
                tk.Label(head, image=self._logo_img, bg=bg, bd=0).pack(side="left", padx=(0, 10))
            except Exception:
                pass

        title_col = tk.Frame(head, bg=bg)
        title_col.pack(side="left", fill="x", expand=True)

        heading = (
            "Güncelleme Kuruluma Hazır"
            if self._already_downloaded
            else "Yeni Sürüm Mevcut"
        )
        tk.Label(
            title_col,
            text=f"{APP_NAME} — {heading}",
            bg=bg,
            fg=fg,
            font=("Segoe UI Variable Text Semibold", 11),
            anchor="w",
        ).pack(fill="x")

        size_txt = _format_size(self._release.installer_size)
        meta_parts = [f"Yayın: {self._release.published_display}"]
        if size_txt:
            meta_parts.append(size_txt)
        if self._release.is_prerelease:
            meta_parts.append("Beta")
        tk.Label(
            title_col,
            text="  ·  ".join(meta_parts),
            bg=bg,
            fg=muted,
            font=("Segoe UI", 8),
            anchor="w",
        ).pack(fill="x")

        # Version comparison card
        ver_card = tk.Frame(
            outer,
            bg=surf,
            padx=12,
            pady=9,
            highlightthickness=1,
            highlightbackground=border,
        )
        ver_card.pack(fill="x", pady=(0, 12))

        tk.Label(
            ver_card,
            text=f"Mevcut: v{self._current}",
            bg=surf,
            fg=muted,
            font=("Segoe UI Semibold", 9),
        ).pack(side="left")

        tk.Label(
            ver_card,
            text="→",
            bg=surf,
            fg=muted,
            font=("Segoe UI", 9),
            padx=8,
        ).pack(side="left")

        tk.Label(
            ver_card,
            text=f"Yeni: v{self._release.version}",
            bg=surf,
            fg=accent,
            font=("Segoe UI", 9, "bold"),
        ).pack(side="left")

        # Scrollable Release Notes (Yenilikler & Hata Düzeltmeleri)
        tk.Label(
            outer,
            text="Yenilikler ve Düzeltmeler",
            bg=bg,
            fg=fg,
            font=("Segoe UI Semibold", 9),
            anchor="w",
        ).pack(fill="x", pady=(0, 5))

        notes_frame = tk.Frame(
            outer,
            bg=surf,
            highlightthickness=1,
            highlightbackground=border,
        )
        notes_frame.pack(fill="both", expand=True, pady=(0, 14))

        notes_text = tk.Text(
            notes_frame,
            bg=surf,
            fg=fg,
            font=("Segoe UI", 9),
            wrap="word",
            relief="flat",
            bd=0,
            padx=10,
            pady=8,
            highlightthickness=0,
            cursor="arrow",
        )
        sb = tk.Scrollbar(notes_frame, orient="vertical", command=notes_text.yview)
        notes_text.configure(yscrollcommand=sb.set)
        notes_text.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        notes_text.tag_configure("sec", foreground=accent, font=("Segoe UI Semibold", 9))
        notes_text.tag_configure("item", foreground=fg, font=("Segoe UI", 9))

        if self._release.highlights or self._release.fixes:
            if self._release.highlights:
                notes_text.insert("end", "Yenilikler\n", "sec")
                for line in self._release.highlights:
                    notes_text.insert("end", f"  • {line}\n", "item")
                notes_text.insert("end", "\n", "item")
            if self._release.fixes:
                notes_text.insert("end", "Hata Düzeltmeleri\n", "sec")
                for line in self._release.fixes:
                    notes_text.insert("end", f"  • {line}\n", "item")
        elif self._release.body:
            notes_text.insert("end", self._release.body, "item")
        else:
            notes_text.insert("end", "Performans iyileştirmeleri ve kararlılık güncellemeleri.", "item")

        notes_text.configure(state="disabled")

        # Action bar
        btn_bar = tk.Frame(outer, bg=bg)
        btn_bar.pack(fill="x")

        if self._on_skip is not None:
            skip_btn = tk.Button(
                btn_bar,
                text="Bu Sürümü Atla",
                bg=bg,
                fg=muted,
                activebackground=surf,
                activeforeground=fg,
                font=("Segoe UI", 8),
                relief="flat",
                bd=0,
                padx=8,
                pady=6,
                cursor="hand2",
                command=self._handle_skip,
            )
            skip_btn.pack(side="left")

        primary_label = (
            "Kurulumu Başlat" if self._already_downloaded else "Güncellemeyi İndir"
        )
        primary_btn = tk.Button(
            btn_bar,
            text=primary_label,
            bg=accent,
            fg=btn_fg,
            activebackground=blend_hex(accent, "#FFFFFF", 0.12),
            activeforeground=btn_fg,
            font=("Segoe UI Semibold", 9),
            relief="flat",
            bd=0,
            padx=16,
            pady=6,
            cursor="hand2",
            command=self._handle_primary,
        )
        primary_btn.pack(side="right")

        later_btn = tk.Button(
            btn_bar,
            text="Daha Sonra",
            bg=surf,
            fg=fg,
            activebackground=border,
            activeforeground=fg,
            font=("Segoe UI", 9),
            relief="flat",
            bd=0,
            padx=14,
            pady=6,
            cursor="hand2",
            command=self._handle_later,
        )
        later_btn.pack(side="right", padx=(0, 8))

    def _handle_primary(self) -> None:
        cb = self._on_primary
        self.destroy()
        if cb is not None:
            cb()

    def _handle_later(self) -> None:
        cb = self._on_later
        self.destroy()
        if cb is not None:
            cb()

    def _handle_skip(self) -> None:
        cb = self._on_skip
        ver = str(self._release.version)
        self.destroy()
        if cb is not None:
            cb(ver)
