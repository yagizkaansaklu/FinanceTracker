"""Reusable, lightweight, zero-leak UI primitives for FinanceTracker."""

from __future__ import annotations

import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from typing import Callable

from .themes import blend_hex


@dataclass(frozen=True)
class FontSet:
    """Resolved Windows UI, tabular numeric, and Fluent icon font families."""
    ui_regular: str
    ui_semibold: str
    num_regular: str
    num_semibold: str
    icon: str | None


def resolve_fonts(root: tk.Tk) -> FontSet:
    """Detect optimal Windows 11/10 fonts with verified equal-width tabular numerals."""
    try:
        available = set(tkfont.families(root))
    except Exception:
        available = set()

    if "Segoe UI Variable Text" in available:
        ui_reg = "Segoe UI Variable Text"
        ui_semi = (
            "Segoe UI Variable Text Semibold"
            if "Segoe UI Variable Text Semibold" in available
            else "Segoe UI Semibold"
            if "Segoe UI Semibold" in available
            else ui_reg
        )
    else:
        ui_reg = "Segoe UI"
        ui_semi = "Segoe UI Semibold" if "Segoe UI Semibold" in available else "Segoe UI"

    # Segoe UI has verified equal-width tabular numerals on Windows (0-9 identical width)
    num_reg = "Segoe UI" if "Segoe UI" in available else ui_reg
    num_semi = "Segoe UI Semibold" if "Segoe UI Semibold" in available else ui_semi

    icon: str | None = None
    if "Segoe Fluent Icons" in available:
        icon = "Segoe Fluent Icons"
    elif "Segoe MDL2 Assets" in available:
        icon = "Segoe MDL2 Assets"

    return FontSet(
        ui_regular=ui_reg,
        ui_semibold=ui_semi,
        num_regular=num_reg,
        num_semibold=num_semi,
        icon=icon,
    )


def draw_rounded_rect(
    canvas: tk.Canvas,
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    radius: float,
    fill: str,
) -> tuple[int, int, int, int, int, int]:
    """Draw a crisp rounded rectangle with 4 corner circles + 2 overlapping rects."""
    r = max(1.0, min(radius, (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    d = r * 2.0
    tl = canvas.create_oval(x0, y0, x0 + d, y0 + d, fill=fill, outline="", width=0)
    tr = canvas.create_oval(x1 - d, y0, x1, y0 + d, fill=fill, outline="", width=0)
    bl = canvas.create_oval(x0, y1 - d, x0 + d, y1, fill=fill, outline="", width=0)
    br = canvas.create_oval(x1 - d, y1 - d, x1, y1, fill=fill, outline="", width=0)
    h_rect = canvas.create_rectangle(x0 + r, y0, x1 - r, y1, fill=fill, outline="", width=0)
    v_rect = canvas.create_rectangle(x0, y0 + r, x1, y1 - r, fill=fill, outline="", width=0)
    return tl, tr, bl, br, h_rect, v_rect


def update_rounded_rect_coords(
    canvas: tk.Canvas,
    parts: tuple[int, int, int, int, int, int],
    x0: float,
    y0: float,
    x1: float,
    y1: float,
    radius: float,
) -> None:
    """Reposition an existing rounded rectangle without creating new canvas items."""
    r = max(1.0, min(radius, (x1 - x0) / 2.0, (y1 - y0) / 2.0))
    d = r * 2.0
    tl, tr, bl, br, h_rect, v_rect = parts
    canvas.coords(tl, x0, y0, x0 + d, y0 + d)
    canvas.coords(tr, x1 - d, y0, x1, y0 + d)
    canvas.coords(bl, x0, y1 - d, x0 + d, y1)
    canvas.coords(br, x1 - d, y1 - d, x1, y1)
    canvas.coords(h_rect, x0 + r, y0, x1 - r, y1)
    canvas.coords(v_rect, x0, y0 + r, x1, y1 - r)


class TooltipManager:
    """Single shared themed tooltip popup (zero window leak, minimal RAM)."""

    def __init__(self, root: tk.Tk, font_family: str) -> None:
        self._root = root
        self._font = (font_family, 8)
        self._tip_win: tk.Toplevel | None = None
        self._after_id: str | None = None
        self._bg = "#181A1F"
        self._fg = "#F2F4F7"
        self._border = "#2E323D"

    def set_theme(self, bg: str, fg: str, border: str) -> None:
        self._bg = bg
        self._fg = fg
        self._border = border

    def attach(self, widget: tk.Widget, text_or_fn: str | Callable[[], str]) -> None:
        widget.bind("<Enter>", lambda _e, w=widget, t=text_or_fn: self._schedule(w, t), add="+")
        widget.bind("<Leave>", lambda _e: self.hide(), add="+")
        widget.bind("<ButtonPress-1>", lambda _e: self.hide(), add="+")

    def _schedule(self, widget: tk.Widget, text_or_fn: str | Callable[[], str]) -> None:
        self.hide()
        self._after_id = self._root.after(420, lambda: self._show(widget, text_or_fn))

    def _show(self, widget: tk.Widget, text_or_fn: str | Callable[[], str]) -> None:
        self._after_id = None
        try:
            if not widget.winfo_exists():
                return
            text = text_or_fn() if callable(text_or_fn) else text_or_fn
            if not text:
                return
            x = widget.winfo_rootx() + widget.winfo_width() // 2
            y = widget.winfo_rooty() + widget.winfo_height() + 6
        except Exception:
            return

        win = tk.Toplevel(self._root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.configure(bg=self._border)

        inner = tk.Label(
            win,
            text=text,
            bg=self._bg,
            fg=self._fg,
            font=self._font,
            padx=8,
            pady=4,
        )
        inner.pack(padx=1, pady=1)

        win.update_idletasks()
        tw = win.winfo_reqwidth()
        th = win.winfo_reqheight()
        # Keep tooltip near cursor and prevent right-edge clipping
        scr_w = self._root.winfo_screenwidth()
        pos_x = max(8, min(x - tw // 2, scr_w - tw - 8))
        pos_y = y
        if pos_y + th > self._root.winfo_screenheight() - 12:
            pos_y = max(8, widget.winfo_rooty() - th - 6)
        win.geometry(f"+{pos_x}+{pos_y}")
        self._tip_win = win

    def hide(self) -> None:
        if self._after_id is not None:
            try:
                self._root.after_cancel(self._after_id)
            except Exception:
                pass
            self._after_id = None
        if self._tip_win is not None:
            try:
                self._tip_win.destroy()
            except Exception:
                pass
            self._tip_win = None


class FluentIconButton:
    """Compact uniform icon button with hover, active press feedback, and toggle support."""

    def __init__(
        self,
        parent: tk.Widget,
        glyph: str,
        font_spec: tuple[str, int],
        command: Callable[[], None],
        size: int = 24,
        danger: bool = False,
    ) -> None:
        self._command = command
        self._danger = danger
        self._hovered = False
        self._pressed = False
        self._active = False
        self._palette: dict[str, str] = {}
        self._host_bg = "#181A1F"

        self.canvas = tk.Canvas(
            parent,
            width=size,
            height=size,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._bg_parts = draw_rounded_rect(self.canvas, 1, 1, size - 1, size - 1, 6, fill="")
        self._glyph_id = self.canvas.create_text(size / 2, size / 2, text=glyph, font=font_spec)

        self.canvas.bind("<Enter>", self._on_enter)
        self.canvas.bind("<Leave>", self._on_leave)
        self.canvas.bind("<ButtonPress-1>", self._on_press)
        self.canvas.bind("<ButtonRelease-1>", self._on_release)

    def set_glyph(self, glyph: str) -> None:
        self.canvas.itemconfigure(self._glyph_id, text=glyph)

    def set_active(self, active: bool) -> None:
        self._active = active
        self._render()

    def apply_theme(self, palette: dict[str, str], host_bg: str) -> None:
        self._palette = palette
        self._host_bg = host_bg
        self.canvas.configure(bg=host_bg)
        self._render()

    def _on_enter(self, _e: tk.Event) -> None:
        self._hovered = True
        self._render()

    def _on_leave(self, _e: tk.Event) -> None:
        self._hovered = False
        self._pressed = False
        self._render()

    def _on_press(self, _e: tk.Event) -> str:
        self._pressed = True
        self._render()
        return "break"

    def _on_release(self, event: tk.Event) -> str:
        was_pressed = self._pressed
        self._pressed = False
        self._render()
        if was_pressed and 0 <= event.x <= self.canvas.winfo_width() and 0 <= event.y <= self.canvas.winfo_height():
            self._command()
        return "break"

    def _render(self) -> None:
        if not self._palette:
            return
        p = self._palette
        host = self._host_bg
        if self._danger:
            if self._pressed:
                fill = p["down"]
                fg = "#FFFFFF"
            elif self._hovered:
                fill = blend_hex(host, p["down"], 0.25)
                fg = p["down"]
            else:
                fill = ""
                fg = p["muted"]
        elif self._active:
            if self._pressed:
                fill = blend_hex(host, p["accent"], 0.34)
            elif self._hovered:
                fill = blend_hex(host, p["accent"], 0.26)
            else:
                fill = blend_hex(host, p["accent"], 0.16)
            fg = p["accent"]
        else:
            if self._pressed:
                fill = blend_hex(host, p["text"], 0.16)
                fg = p["text"]
            elif self._hovered:
                fill = blend_hex(host, p["text"], 0.09)
                fg = p["text"]
            else:
                fill = ""
                fg = p["muted"]

        for part in self._bg_parts:
            self.canvas.itemconfigure(part, fill=fill)
        self.canvas.itemconfigure(self._glyph_id, fill=fg)


class ChangeBadge:
    """Metric-measured compact rounded percentage indicator that never clips or overflows."""

    def __init__(self, parent: tk.Widget, width: int = 72, height: int = 20) -> None:
        self._w = width
        self._h = height
        self._last_text = ""
        self._last_fill = ""
        self._last_fg = ""

        self.canvas = tk.Canvas(
            parent,
            width=width,
            height=height,
            highlightthickness=0,
            bd=0,
        )
        self._parts = draw_rounded_rect(self.canvas, 0, 1, width, height - 1, 6, fill="")
        self._text_id = self.canvas.create_text(width / 2, height / 2, text="—")

    def resize(self, width: int, height: int, font_spec: tuple) -> None:
        if width != self._w or height != self._h:
            self._w = width
            self._h = height
            self.canvas.configure(width=width, height=height)
            update_rounded_rect_coords(self.canvas, self._parts, 0, 1, width, height - 1, 6)
            self.canvas.coords(self._text_id, width / 2, height / 2)
        self.canvas.itemconfigure(self._text_id, font=font_spec)

    def set_host_bg(self, bg: str) -> None:
        self.canvas.configure(bg=bg)

    def set_value(self, text: str, fill: str, fg: str) -> None:
        if fill != self._last_fill:
            for part in self._parts:
                self.canvas.itemconfigure(part, fill=fill)
            self._last_fill = fill
        if text != self._last_text or fg != self._last_fg:
            self.canvas.itemconfigure(self._text_id, text=text, fill=fg)
            self._last_text = text
            self._last_fg = fg
