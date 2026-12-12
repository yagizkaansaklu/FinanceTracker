"""Modern download progress, SHA-256 verification, and install confirmation dialog."""

from __future__ import annotations

import tkinter as tk
from typing import Callable

from config.version import APP_NAME
from finance_tracker.constants import APP_ICON_PATH, LOGO_32_PATH
from finance_tracker.themes import blend_hex
from updater.update_checker import ReleaseInfo
from updater.update_downloader import DownloadResult


def _fmt_mb(num_bytes: int) -> str:
    mb = num_bytes / (1024 * 1024)
    return f"{mb:.2f} MB".replace(".", ",")


class UpdateProgressDialog(tk.Toplevel):
    """Shows live download progress, SHA-256 verification, cancellation, and install approval."""

    def __init__(
        self,
        parent: tk.Tk,
        palette: dict[str, str],
        theme_mode: str,
        release: ReleaseInfo,
        on_cancel: Callable[[], None],
        on_confirm_install: Callable[[DownloadResult], None],
    ) -> None:
        super().__init__(parent)
        self._p = palette
        self._mode = theme_mode
        self._release = release
        self._on_cancel = on_cancel
        self._on_confirm_install = on_confirm_install
        self._download_result: DownloadResult | None = None
        self._finished = False
        self._logo_img: tk.PhotoImage | None = None

        self.title(f"{APP_NAME} — Güncelleme İndiriliyor")
        self.resizable(False, False)
        self.attributes("-topmost", True)
        self.configure(bg=palette["bg"])
        if APP_ICON_PATH.exists():
            try:
                self.iconbitmap(str(APP_ICON_PATH))
            except Exception:
                pass
        self.protocol("WM_DELETE_WINDOW", self._handle_cancel_or_close)

        self._build_ui()
        self._center_window()

    def _center_window(self) -> None:
        self.update_idletasks()
        w, h = 420, 226
        scr_w = self.winfo_screenwidth()
        scr_h = self.winfo_screenheight()
        x = max(20, (scr_w - w) // 2)
        y = max(20, (scr_h - h) // 2)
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

        head = tk.Frame(outer, bg=bg)
        head.pack(fill="x", pady=(0, 12))

        if LOGO_32_PATH.exists():
            try:
                self._logo_img = tk.PhotoImage(file=str(LOGO_32_PATH))
                tk.Label(head, image=self._logo_img, bg=bg, bd=0).pack(side="left", padx=(0, 10))
            except Exception:
                pass

        head_txt = tk.Frame(head, bg=bg)
        head_txt.pack(side="left", fill="x", expand=True)
        self._title_lbl = tk.Label(
            head_txt,
            text=f"{APP_NAME} v{self._release.version} indiriliyor...",
            bg=bg,
            fg=fg,
            font=("Segoe UI Variable Text Semibold", 10),
            anchor="w",
        )
        self._title_lbl.pack(fill="x")

        self._status_lbl = tk.Label(
            head_txt,
            text="Güvenli HTTPS bağlantısı kuruluyor...",
            bg=bg,
            fg=muted,
            font=("Segoe UI", 8),
            anchor="w",
        )
        self._status_lbl.pack(fill="x", pady=(2, 0))

        # Sleek flat custom progress bar
        self._bar_w = 384
        self._bar_h = 8
        self._bar_canvas = tk.Canvas(
            outer,
            width=self._bar_w,
            height=self._bar_h,
            bg=surf,
            highlightthickness=1,
            highlightbackground=border,
            bd=0,
        )
        self._bar_canvas.pack(fill="x", pady=(6, 6))
        self._bar_fill = self._bar_canvas.create_rectangle(
            0, 0, 0, self._bar_h, fill=accent, outline="", width=0
        )

        # Stats row: MB downloaded / total MB | percentage
        stats = tk.Frame(outer, bg=bg)
        stats.pack(fill="x", pady=(0, 14))
        self._size_lbl = tk.Label(
            stats,
            text="0,00 MB",
            bg=bg,
            fg=muted,
            font=("Segoe UI", 8),
            anchor="w",
        )
        self._size_lbl.pack(side="left")

        self._pct_lbl = tk.Label(
            stats,
            text="%0",
            bg=bg,
            fg=fg,
            font=("Segoe UI", 8, "bold"),
            anchor="e",
        )
        self._pct_lbl.pack(side="right")

        # Detail message line (for SHA-256 result or errors)
        self._detail_lbl = tk.Label(
            outer,
            text="",
            bg=bg,
            fg=muted,
            font=("Segoe UI", 8),
            anchor="w",
            wraplength=384,
            justify="left",
        )
        self._detail_lbl.pack(fill="x", pady=(0, 10))

        # Action buttons
        btn_row = tk.Frame(outer, bg=bg)
        btn_row.pack(fill="x", side="bottom")

        self._install_btn = tk.Button(
            btn_row,
            text="Kurulumu Başlat",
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
            command=self._handle_install,
        )

        self._cancel_btn = tk.Button(
            btn_row,
            text="İptal Et",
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
            command=self._handle_cancel_or_close,
        )
        self._cancel_btn.pack(side="right")

    def update_progress(self, downloaded: int, total: int, percent: float) -> None:
        if not self.winfo_exists() or self._finished:
            return
        pct = max(0.0, min(100.0, percent))
        fill_w = int((self._bar_w * pct) / 100.0)
        self._bar_canvas.coords(self._bar_fill, 0, 0, fill_w, self._bar_h)
        if total > 0:
            self._size_lbl.configure(text=f"{_fmt_mb(downloaded)} / {_fmt_mb(total)}")
            self._pct_lbl.configure(text=f"%{int(round(pct))}")
        else:
            self._size_lbl.configure(text=_fmt_mb(downloaded))
            self._pct_lbl.configure(text="...")
        if pct >= 100.0:
            self._status_lbl.configure(text="SHA-256 güvenlik doğrulaması yapılıyor...")
        else:
            self._status_lbl.configure(text="GitHub Releases üzerinden indiriliyor...")

    def show_result(self, result: DownloadResult) -> None:
        if not self.winfo_exists():
            return
        self._finished = True
        self._download_result = result
        p = self._p

        if result.ok:
            self._bar_canvas.coords(self._bar_fill, 0, 0, self._bar_w, self._bar_h)
            self._bar_canvas.itemconfigure(self._bar_fill, fill=p["up"])
            self._pct_lbl.configure(text="%100", fg=p["up"])
            self._title_lbl.configure(text=f"{APP_NAME} v{self._release.version} kuruluma hazır")
            self._status_lbl.configure(text="SHA-256 bütünlük doğrulaması başarılı.", fg=p["up"])
            self._detail_lbl.configure(
                text="Kurulumu onayladığınızda uygulama kapanacak, güncellenecek ve ayarlarınız korunacaktır.",
                fg=p["muted"],
            )
            self._cancel_btn.configure(text="Daha Sonra")
            self._install_btn.pack(side="right", padx=(8, 0))
        elif result.cancelled:
            self._title_lbl.configure(text="İndirme iptal edildi")
            self._status_lbl.configure(text="İndirme durduruldu ve geçici dosya temizlendi.", fg=p["muted"])
            self._cancel_btn.configure(text="Kapat")
        else:
            self._bar_canvas.itemconfigure(self._bar_fill, fill=p["down"])
            self._title_lbl.configure(text="Güncelleme indirilemedi")
            self._status_lbl.configure(text="İşlem güvenlik veya bağlantı hatasıyla durduruldu.", fg=p["down"])
            self._detail_lbl.configure(text=result.error_message, fg=p["down"])
            self._cancel_btn.configure(text="Kapat")

    def show_install_error(self, message: str) -> None:
        if not self.winfo_exists():
            return
        self._detail_lbl.configure(text=message, fg=self._p["down"])
        self._install_btn.pack_forget()
        self._cancel_btn.configure(text="Kapat")

    def _handle_install(self) -> None:
        if self._download_result is not None and self._download_result.ok:
            self._on_confirm_install(self._download_result)

    def _handle_cancel_or_close(self) -> None:
        if not self._finished:
            self._on_cancel()
        self.destroy()
