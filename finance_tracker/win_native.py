"""Pure-ctypes Windows native helpers: DPI, multi-monitor, autostart, tray icon, global hotkey.

Zero third-party dependencies. Written to be 32-bit and 64-bit Python safe.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import queue
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from .constants import (
    APP_ICON_PATH,
    APP_NAME,
    APP_TITLE,
    HOTKEY_OPTIONS,
    MUTEX_NAME,
    REGISTRY_RUN_PATH,
    REGISTRY_VALUE_NAME,
)

try:
    import winreg
except ImportError:  # pragma: no cover
    winreg = None  # type: ignore[assignment]

IS_WINDOWS = sys.platform == "win32"

# Pointer-sized types (safe on both 32-bit and 64-bit Python)
LRESULT = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t
LONG_PTR = ctypes.c_ssize_t

# Win32 constants
ERROR_ALREADY_EXISTS = 183
WM_DESTROY = 0x0002
WM_CLOSE = 0x0010
WM_COMMAND = 0x0111
WM_HOTKEY = 0x0312
WM_USER = 0x0400
WM_TRAYICON = WM_USER + 20
WM_SHOW_EXISTING = WM_USER + 42
WM_UPDATE_HOTKEY = WM_USER + 43

WM_LBUTTONUP = 0x0202
WM_LBUTTONDBLCLK = 0x0203
WM_RBUTTONUP = 0x0205
WM_CONTEXTMENU = 0x007B

NIM_ADD = 0x00000000
NIM_MODIFY = 0x00000001
NIM_DELETE = 0x00000002
NIF_MESSAGE = 0x00000001
NIF_ICON = 0x00000002
NIF_TIP = 0x00000004

MF_STRING = 0x00000000
MF_CHECKED = 0x00000008
MF_SEPARATOR = 0x00000800
TPM_RIGHTALIGN = 0x0008
TPM_BOTTOMALIGN = 0x0020
TPM_RETURNCMD = 0x0100
TPM_NONOTIFY = 0x0080

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040

SW_RESTORE = 9
SW_SHOWNOACTIVATE = 4
GW_HWNDPREV = 3
HWND_TOP = 0
HWND_BOTTOM = 1
HWND_TOPMOST = -1
HWND_NOTOPMOST = -2

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x0010

DWMWA_USE_IMMERSIVE_DARK_MODE = 20
DWMWA_WINDOW_CORNER_PREFERENCE = 33
DWMWA_BORDER_COLOR = 34
DWMWA_SYSTEMBACKDROP_TYPE = 38
DWMWCP_DEFAULT = 0
DWMWCP_DONOTROUND = 1
DWMWCP_ROUND = 2
DWMWCP_ROUNDSMALL = 3

WCA_ACCENT_POLICY = 19
ACCENT_DISABLED = 0
ACCENT_ENABLE_BLURBEHIND = 3
ACCENT_ENABLE_ACRYLICBLURBEHIND = 4

GA_ROOT = 2

MOD_NOREPEAT = 0x4000
HOTKEY_ID = 1

# Tray menu command IDs
CMD_TOGGLE = 1001
CMD_REFRESH = 1002
CMD_TOGGLE_THEME = 1003
CMD_TOGGLE_TOPMOST = 1004
CMD_TOGGLE_LOCK = 1005
CMD_SETTINGS = 1006
CMD_EXIT = 1007

TRAY_WINDOW_CLASS = "FinanceTrackerTrayHiddenClass_v1"
TRAY_WINDOW_TITLE = "FinanceTrackerTrayHiddenWindow_v1"

HOTKEY_LOOKUP: dict[str, tuple[int, int]] = {
    label: (mods, vk) for label, mods, vk in HOTKEY_OPTIONS
}


@dataclass(frozen=True)
class MonitorInfo:
    """Geometry and metadata for a single display monitor."""
    index: int
    name: str
    is_primary: bool
    left: int
    top: int
    right: int
    bottom: int
    work_left: int
    work_top: int
    work_right: int
    work_bottom: int

    @property
    def width(self) -> int:
        return self.right - self.left

    @property
    def height(self) -> int:
        return self.bottom - self.top

    @property
    def work_width(self) -> int:
        return self.work_right - self.work_left

    @property
    def work_height(self) -> int:
        return self.work_bottom - self.work_top

    @property
    def label(self) -> str:
        primary_tag = " (Ana)" if self.is_primary else ""
        return f"Ekran {self.index + 1}{primary_tag} — {self.width}×{self.height}"


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor V2 DPI awareness for crisp text on HiDPI displays."""
    if not IS_WINDOWS:
        return
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        user32 = ctypes.windll.user32
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext.restype = wt.BOOL
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        shcore = ctypes.windll.shcore
        shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
        shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class SingleInstanceGuard:
    """Prevent duplicate background instances from piling up in RAM."""

    def __init__(self, mutex_name: str = MUTEX_NAME) -> None:
        self._handle: int | None = None
        self.already_running = False
        if not IS_WINDOWS:
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateMutexW.argtypes = [wt.LPVOID, wt.BOOL, wt.LPCWSTR]
        kernel32.CreateMutexW.restype = wt.HANDLE
        handle = kernel32.CreateMutexW(None, False, mutex_name)
        last_err = ctypes.get_last_error()
        if handle:
            self._handle = int(handle)
        if last_err == ERROR_ALREADY_EXISTS:
            self.already_running = True

    def notify_existing_instance(self) -> bool:
        """Ask the already-running instance to show its widget."""
        if not IS_WINDOWS:
            return False
        try:
            user32 = ctypes.windll.user32
            user32.FindWindowW.argtypes = [wt.LPCWSTR, wt.LPCWSTR]
            user32.FindWindowW.restype = wt.HWND
            user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
            user32.PostMessageW.restype = wt.BOOL
            hwnd = user32.FindWindowW(TRAY_WINDOW_CLASS, TRAY_WINDOW_TITLE)
            if hwnd:
                user32.PostMessageW(hwnd, WM_SHOW_EXISTING, 0, 0)
                return True
        except Exception:
            pass
        return False

    def release(self) -> None:
        if self._handle and IS_WINDOWS:
            try:
                kernel32 = ctypes.windll.kernel32
                kernel32.CloseHandle.argtypes = [wt.HANDLE]
                kernel32.CloseHandle.restype = wt.BOOL
                kernel32.CloseHandle(wt.HANDLE(self._handle))
            except Exception:
                pass
            self._handle = None


class _MONITORINFOEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("rcMonitor", wt.RECT),
        ("rcWork", wt.RECT),
        ("dwFlags", wt.DWORD),
        ("szDevice", wt.WCHAR * 32),
    ]


def get_monitors() -> list[MonitorInfo]:
    """Enumerate all connected monitors with exact virtual-screen coordinates."""
    if not IS_WINDOWS:
        return [MonitorInfo(0, "DISPLAY1", True, 0, 0, 1920, 1080, 0, 0, 1920, 1040)]

    monitors: list[MonitorInfo] = []
    user32 = ctypes.windll.user32
    MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wt.BOOL, wt.HMONITOR, wt.HDC, ctypes.POINTER(wt.RECT), wt.LPARAM
    )
    user32.EnumDisplayMonitors.argtypes = [wt.HDC, wt.LPVOID, MONITORENUMPROC, wt.LPARAM]
    user32.EnumDisplayMonitors.restype = wt.BOOL
    user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
    user32.GetMonitorInfoW.restype = wt.BOOL

    def _callback(hmonitor, _hdc, _lprect, _lparam):
        info = _MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            monitors.append(
                MonitorInfo(
                    index=len(monitors),
                    name=info.szDevice or f"DISPLAY{len(monitors) + 1}",
                    is_primary=bool(info.dwFlags & 1),
                    left=info.rcMonitor.left,
                    top=info.rcMonitor.top,
                    right=info.rcMonitor.right,
                    bottom=info.rcMonitor.bottom,
                    work_left=info.rcWork.left,
                    work_top=info.rcWork.top,
                    work_right=info.rcWork.right,
                    work_bottom=info.rcWork.bottom,
                )
            )
        return True

    try:
        cb = MONITORENUMPROC(_callback)
        user32.EnumDisplayMonitors(None, None, cb, 0)
    except Exception:
        pass

    if not monitors:
        w = user32.GetSystemMetrics(0) or 1920
        h = user32.GetSystemMetrics(1) or 1080
        monitors.append(MonitorInfo(0, "PRIMARY", True, 0, 0, w, h, 0, 0, w, max(200, h - 48)))

    # Keep primary first for intuitive indexing, then left-to-right
    monitors.sort(key=lambda m: (not m.is_primary, m.left, m.top))
    return [
        MonitorInfo(
            index=idx,
            name=m.name,
            is_primary=m.is_primary,
            left=m.left,
            top=m.top,
            right=m.right,
            bottom=m.bottom,
            work_left=m.work_left,
            work_top=m.work_top,
            work_right=m.work_right,
            work_bottom=m.work_bottom,
        )
        for idx, m in enumerate(monitors)
    ]


def ensure_position_visible(
    x: int | None,
    y: int | None,
    width: int,
    height: int,
    monitors: list[MonitorInfo] | None = None,
) -> tuple[int, int]:
    """Ensure saved widget coordinates intersect at least one connected monitor.

    Preserves exact multi-monitor coordinates (including negative coordinates on
    monitors left/above primary), and only falls back if the saved monitor was
    disconnected or position is unset.
    """
    mons = monitors if monitors is not None else get_monitors()
    primary = next((m for m in mons if m.is_primary), mons[0])

    if x is None or y is None:
        # Default: top-right corner of primary monitor with subtle breathing room
        margin = 20
        return (
            max(primary.work_left, primary.work_right - width - margin),
            primary.work_top + margin,
        )

    # Check if at least 60x40 px of the widget header area sits inside any monitor
    for mon in mons:
        overlap_w = min(x + width, mon.right) - max(x, mon.left)
        overlap_h = min(y + height, mon.bottom) - max(y, mon.top)
        if overlap_w >= 60 and overlap_h >= 40:
            return x, y

    # Disconnected monitor fallback -> primary top-right
    margin = 20
    return (
        max(primary.work_left, primary.work_right - width - margin),
        primary.work_top + margin,
    )


class _ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", wt.DWORD),
        ("AnimationId", ctypes.c_int),
    ]


class _WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attribute", ctypes.c_int),
        ("Data", ctypes.c_void_p),
        ("SizeOfData", ctypes.c_size_t),
    ]


def _hex_to_abgr(hex_color: str, alpha_byte: int = 0xCC) -> int:
    """Convert #RRGGBB + alpha byte into Win32 0xAABBGGRR DWORD."""
    c = hex_color.lstrip("#")
    if len(c) != 6:
        return (alpha_byte << 24) | 0x2D2724
    r = int(c[0:2], 16)
    g = int(c[2:4], 16)
    b = int(c[4:6], 16)
    return ((alpha_byte & 0xFF) << 24) | (b << 16) | (g << 8) | r


def _hex_to_colorref(hex_color: str) -> int:
    """Convert #RRGGBB into Win32 COLORREF (0x00BBGGRR)."""
    return _hex_to_abgr(hex_color, alpha_byte=0x00)


def resolve_root_hwnd(tk_hwnd: int) -> int:
    """Resolve the true top-level Windows HWND for a Tkinter root window."""
    if not IS_WINDOWS or not tk_hwnd:
        return tk_hwnd
    try:
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
        user32.GetAncestor.restype = wt.HWND
        root_hwnd = user32.GetAncestor(wt.HWND(tk_hwnd), GA_ROOT)
        return int(root_hwnd) if root_hwnd else tk_hwnd
    except Exception:
        return tk_hwnd


def apply_window_round_region(tk_hwnd: int, width: int, height: int, radius: int) -> None:
    """Apply smooth rounded clipping region on top-level HWND when radius > 10px.

    When radius <= 10, clears the custom region so Windows 11's native hardware-
    antialiased DWMWCP_ROUND corners and drop shadow render cleanly.
    """
    if not IS_WINDOWS or not tk_hwnd:
        return
    hwnd = resolve_root_hwnd(tk_hwnd)
    try:
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        user32.SetWindowRgn.argtypes = [wt.HWND, wt.HRGN, wt.BOOL]
        user32.SetWindowRgn.restype = ctypes.c_int

        if radius <= 10:
            user32.SetWindowRgn(wt.HWND(hwnd), None, True)
            return

        gdi32.CreateRoundRectRgn.argtypes = [
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int
        ]
        gdi32.CreateRoundRectRgn.restype = wt.HRGN
        diam = radius * 2
        # Windows takes ownership of the HRGN after a successful SetWindowRgn call
        hrgn = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, diam, diam)
        if hrgn:
            if not user32.SetWindowRgn(wt.HWND(hwnd), hrgn, True):
                gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
                gdi32.DeleteObject(hrgn)
    except Exception:
        pass


def apply_widget_window_style(
    tk_hwnd: int,
    rounded: bool = True,
    tool_window: bool = True,
    blur_enabled: bool = True,
    tint_hex: str = "#24272D",
    border_hex: str = "#3E4450",
    dark_mode: bool = True,
    blur_opacity: float = 0.78,
) -> None:
    """Apply tool-window style, Windows 11 rounded corners, border tint, and Acrylic blur."""
    if not IS_WINDOWS or not tk_hwnd:
        return
    hwnd = resolve_root_hwnd(tk_hwnd)
    try:
        user32 = ctypes.windll.user32
        if tool_window:
            get_wl = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
            set_wl = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
            get_wl.argtypes = [wt.HWND, ctypes.c_int]
            get_wl.restype = LONG_PTR
            set_wl.argtypes = [wt.HWND, ctypes.c_int, LONG_PTR]
            set_wl.restype = LONG_PTR
            style = get_wl(wt.HWND(hwnd), GWL_EXSTYLE)
            new_style = (style | WS_EX_TOOLWINDOW) & ~WS_EX_APPWINDOW
            if new_style != style:
                set_wl(wt.HWND(hwnd), GWL_EXSTYLE, new_style)
                user32.SetWindowPos.argtypes = [
                    wt.HWND, wt.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT
                ]
                user32.SetWindowPos(
                    wt.HWND(hwnd), 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED
                )
    except Exception:
        pass

    # Windows 11 DWM dark mode, native rounded corners, and matching subtle border rim
    try:
        dwmapi = ctypes.windll.dwmapi
        dwmapi.DwmSetWindowAttribute.argtypes = [
            wt.HWND, wt.DWORD, ctypes.c_void_p, wt.DWORD
        ]
        dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

        dark_val = ctypes.c_int(1 if dark_mode else 0)
        dwmapi.DwmSetWindowAttribute(
            wt.HWND(hwnd), DWMWA_USE_IMMERSIVE_DARK_MODE, ctypes.byref(dark_val), ctypes.sizeof(dark_val)
        )

        corner_pref = ctypes.c_int(DWMWCP_ROUND if rounded else DWMWCP_DONOTROUND)
        dwmapi.DwmSetWindowAttribute(
            wt.HWND(hwnd), DWMWA_WINDOW_CORNER_PREFERENCE, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref)
        )

        border_col = ctypes.c_uint32(_hex_to_colorref(border_hex))
        dwmapi.DwmSetWindowAttribute(
            wt.HWND(hwnd), DWMWA_BORDER_COLOR, ctypes.byref(border_col), ctypes.sizeof(border_col)
        )
    except Exception:
        pass

    # Native Windows frosted Acrylic blur behind the window
    try:
        user32 = ctypes.windll.user32
        swca = user32.SetWindowCompositionAttribute
        swca.argtypes = [wt.HWND, ctypes.POINTER(_WINDOWCOMPOSITIONATTRIBDATA)]
        swca.restype = wt.BOOL

        if blur_enabled:
            alpha_byte = max(0x40, min(0xE8, int(round(blur_opacity * 255))))
            grad_color = _hex_to_abgr(tint_hex, alpha_byte=alpha_byte)
            policy = _ACCENT_POLICY(ACCENT_ENABLE_ACRYLICBLURBEHIND, 2, grad_color, 0)
        else:
            policy = _ACCENT_POLICY(ACCENT_DISABLED, 0, 0, 0)

        data = _WINDOWCOMPOSITIONATTRIBDATA(
            WCA_ACCENT_POLICY,
            ctypes.addressof(policy),
            ctypes.sizeof(policy),
        )
        swca(wt.HWND(hwnd), ctypes.byref(data))
    except Exception:
        pass


def is_window_obscured_by_show_desktop(tk_hwnd: int) -> bool:
    """Detect whether Win+D (Show Desktop) has minimized or buried the window behind Desktop.

    Distinguishes Win+D from simply clicking the desktop wallpaper by checking:
    1) IsIconic(root_hwnd) or not IsWindowVisible(root_hwnd), OR
    2) WorkerW / Progman sits ABOVE root_hwnd in the Win32 Z-order (GW_HWNDPREV).
    """
    if not IS_WINDOWS or not tk_hwnd:
        return False
    hwnd = resolve_root_hwnd(tk_hwnd)
    try:
        user32 = ctypes.windll.user32
        user32.IsIconic.argtypes = [wt.HWND]
        user32.IsIconic.restype = wt.BOOL
        user32.IsWindowVisible.argtypes = [wt.HWND]
        user32.IsWindowVisible.restype = wt.BOOL
        user32.GetWindow.argtypes = [wt.HWND, wt.UINT]
        user32.GetWindow.restype = wt.HWND
        user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
        user32.FindWindowExW.restype = wt.HWND

        if user32.IsIconic(wt.HWND(hwnd)) or not user32.IsWindowVisible(wt.HWND(hwnd)):
            return True

        buf = ctypes.create_unicode_buffer(64)
        cur = user32.GetWindow(wt.HWND(hwnd), GW_HWNDPREV)
        steps = 0
        while cur and steps < 120:
            steps += 1
            if user32.IsWindowVisible(cur):
                length = user32.GetClassNameW(cur, buf, 64)
                if length > 0:
                    cls_name = buf.value
                    if cls_name == "Progman":
                        return True
                    if cls_name == "WorkerW":
                        # Only the Desktop host WorkerW carries SHELLDLL_DefView
                        if user32.FindWindowExW(cur, None, "SHELLDLL_DefView", None):
                            return True
            cur = user32.GetWindow(cur, GW_HWNDPREV)
    except Exception:
        pass
    return False


def is_desktop_foreground() -> bool:
    """Return True if the Windows Desktop (Progman or desktop WorkerW) is currently foreground."""
    if not IS_WINDOWS:
        return False
    try:
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wt.HWND
        user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
        user32.GetClassNameW.restype = ctypes.c_int
        user32.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
        user32.FindWindowExW.restype = wt.HWND

        fg = user32.GetForegroundWindow()
        if not fg:
            return False
        buf = ctypes.create_unicode_buffer(64)
        if user32.GetClassNameW(fg, buf, 64) > 0:
            cls_name = buf.value
            if cls_name == "Progman":
                return True
            if cls_name == "WorkerW":
                if user32.FindWindowExW(fg, None, "SHELLDLL_DefView", None):
                    return True
    except Exception:
        pass
    return False


def send_window_to_bottom(tk_hwnd: int) -> None:
    """Place the window at the very bottom of Z-order (behind all normal apps, on desktop)."""
    if not IS_WINDOWS or not tk_hwnd:
        return
    hwnd = resolve_root_hwnd(tk_hwnd)
    try:
        user32 = ctypes.windll.user32
        user32.SetWindowPos.argtypes = [
            wt.HWND, ctypes.c_ssize_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT
        ]
        user32.SetWindowPos.restype = wt.BOOL
        # Ensure NOTOPMOST first, then sink strictly to HWND_BOTTOM without stealing focus
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        user32.SetWindowPos(wt.HWND(hwnd), HWND_BOTTOM, 0, 0, 0, 0, flags)
    except Exception:
        pass


def restore_and_raise_window(tk_hwnd: int, topmost: bool, activate: bool = False) -> None:
    """Reliably restore a frameless window from Win+D / minimized state and enforce Z-order."""
    if not IS_WINDOWS or not tk_hwnd:
        return
    hwnd = resolve_root_hwnd(tk_hwnd)
    try:
        user32 = ctypes.windll.user32
        user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wt.BOOL
        user32.SetWindowPos.argtypes = [
            wt.HWND, ctypes.c_ssize_t, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.UINT
        ]
        user32.SetWindowPos.restype = wt.BOOL

        user32.ShowWindow(wt.HWND(hwnd), SW_RESTORE if activate else SW_SHOWNOACTIVATE)
        z_target = HWND_TOPMOST if topmost else HWND_TOP
        flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW | (0 if activate else SWP_NOACTIVATE)
        user32.SetWindowPos(wt.HWND(hwnd), z_target, 0, 0, 0, 0, flags)
    except Exception:
        pass


def _resolve_launch_command(entry_script: Path) -> str:
    """Build a strictly quoted, shell-free launch command for Windows Registry Run."""
    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        return f'"{exe}"'

    py_exe = Path(sys.executable).resolve()
    pythonw = py_exe.with_name("pythonw.exe")
    launcher = pythonw if pythonw.exists() else py_exe
    script = entry_script.resolve()
    if not script.exists():
        raise FileNotFoundError(f"Entry script not found: {script}")
    return f'"{launcher}" "{script}"'


def is_autostart_enabled() -> bool:
    """Check whether FinanceTracker is configured in HKCU Run."""
    if not IS_WINDOWS or winreg is None:
        return False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REGISTRY_RUN_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, REGISTRY_VALUE_NAME)
            return isinstance(val, str) and bool(val.strip())
    except OSError:
        return False


def set_autostart(enabled: bool, entry_script: Path) -> tuple[bool, str]:
    """Enable or disable Windows auto-start safely under HKCU (no admin required)."""
    if not IS_WINDOWS or winreg is None:
        return False, "Yalnızca Windows'ta desteklenir."
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            REGISTRY_RUN_PATH,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_READ,
        ) as key:
            if enabled:
                cmd = _resolve_launch_command(entry_script)
                winreg.SetValueEx(key, REGISTRY_VALUE_NAME, 0, winreg.REG_SZ, cmd)
                return True, "Windows başlangıcına eklendi."
            else:
                try:
                    winreg.DeleteValue(key, REGISTRY_VALUE_NAME)
                except FileNotFoundError:
                    pass
                return True, "Windows başlangıcından kaldırıldı."
    except Exception as exc:
        return False, f"Başlangıç ayarı değiştirilemedi: {exc}"


# --- Native Win32 System Tray & Global Hotkey Manager ---

class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.UINT),
        ("style", wt.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wt.HINSTANCE),
        ("hIcon", wt.HICON),
        ("hCursor", wt.HCURSOR),
        ("hbrBackground", wt.HBRUSH),
        ("lpszMenuName", wt.LPCWSTR),
        ("lpszClassName", wt.LPCWSTR),
        ("hIconSm", wt.HICON),
    ]


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("hWnd", wt.HWND),
        ("uID", wt.UINT),
        ("uFlags", wt.UINT),
        ("uCallbackMessage", wt.UINT),
        ("hIcon", wt.HICON),
        ("szTip", wt.WCHAR * 128),
        ("dwState", wt.DWORD),
        ("dwStateMask", wt.DWORD),
        ("szInfo", wt.WCHAR * 256),
        ("uVersion", wt.UINT),
        ("szInfoTitle", wt.WCHAR * 64),
        ("dwInfoFlags", wt.DWORD),
    ]


class _BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD),
        ("biWidth", wt.LONG),
        ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD),
        ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD),
        ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG),
        ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD),
        ("biClrImportant", wt.DWORD),
    ]


class _ICONINFO(ctypes.Structure):
    _fields_ = [
        ("fIcon", wt.BOOL),
        ("xHotspot", wt.DWORD),
        ("yHotspot", wt.DWORD),
        ("hbmMask", wt.HBITMAP),
        ("hbmColor", wt.HBITMAP),
    ]


def _load_app_tray_icon() -> int:
    """Load the official FinanceTracker .ico file (falls back to in-memory vector icon)."""
    if IS_WINDOWS and APP_ICON_PATH.exists():
        try:
            user32 = ctypes.windll.user32
            user32.LoadImageW.argtypes = [
                wt.HINSTANCE, wt.LPCWSTR, wt.UINT, ctypes.c_int, ctypes.c_int, wt.UINT
            ]
            user32.LoadImageW.restype = wt.HANDLE
            hicon = user32.LoadImageW(None, str(APP_ICON_PATH), IMAGE_ICON, 32, 32, LR_LOADFROMFILE)
            if hicon:
                return int(hicon)
        except Exception:
            pass
    return _create_minimal_tray_icon()


def _create_minimal_tray_icon() -> int:
    """Create a crisp 32x32 in-memory HICON (minimalist charcoal square + gold bars)."""
    size = 32
    pixels = bytearray(size * size * 4)

    def _set_px(x: int, y: int, r: int, g: int, b: int, a: int = 255) -> None:
        if 0 <= x < size and 0 <= y < size:
            idx = (y * size + x) * 4
            pixels[idx] = b
            pixels[idx + 1] = g
            pixels[idx + 2] = r
            pixels[idx + 3] = a

    # Rounded dark slate square background
    for y in range(size):
        for x in range(size):
            # Subtle 5px rounded corner cutout
            dx = max(0, 5 - x, x - (size - 6))
            dy = max(0, 5 - y, y - (size - 6))
            dist2 = dx * dx + dy * dy
            if dist2 > 26:
                continue
            if dist2 >= 18 or x in (1, size - 2) or y in (1, size - 2):
                _set_px(x, y, 56, 62, 74, 255)  # subtle border
            else:
                _set_px(x, y, 24, 27, 33, 255)  # matte charcoal

    # Minimal ascending 3-bar market icon in warm matte gold (#D4B170)
    bars = [
        (7, 11, 18, 25),
        (14, 18, 13, 25),
        (21, 25, 8, 25),
    ]
    for x0, x1, y0, y1 in bars:
        for y in range(y0, y1):
            for x in range(x0, x1):
                _set_px(x, y, 212, 177, 112, 255)

    gdi32 = ctypes.windll.gdi32
    user32 = ctypes.windll.user32

    bmi = _BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(_BITMAPINFOHEADER)
    bmi.biWidth = size
    bmi.biHeight = -size  # top-down DIB
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bmi.biCompression = 0  # BI_RGB

    bits_ptr = ctypes.c_void_p()
    gdi32.CreateDIBSection.argtypes = [
        wt.HDC, ctypes.c_void_p, wt.UINT, ctypes.POINTER(ctypes.c_void_p), wt.HANDLE, wt.DWORD
    ]
    gdi32.CreateDIBSection.restype = wt.HBITMAP
    hbm_color = gdi32.CreateDIBSection(None, ctypes.byref(bmi), 0, ctypes.byref(bits_ptr), None, 0)
    if not hbm_color or not bits_ptr.value:
        return 0

    ctypes.memmove(bits_ptr.value, bytes(pixels), len(pixels))

    gdi32.CreateBitmap.argtypes = [ctypes.c_int, ctypes.c_int, wt.UINT, wt.UINT, ctypes.c_void_p]
    gdi32.CreateBitmap.restype = wt.HBITMAP
    hbm_mask = gdi32.CreateBitmap(size, size, 1, 1, None)

    icon_info = _ICONINFO()
    icon_info.fIcon = True
    icon_info.xHotspot = 0
    icon_info.yHotspot = 0
    icon_info.hbmMask = hbm_mask
    icon_info.hbmColor = hbm_color

    user32.CreateIconIndirect.argtypes = [ctypes.POINTER(_ICONINFO)]
    user32.CreateIconIndirect.restype = wt.HICON
    hicon = user32.CreateIconIndirect(ctypes.byref(icon_info))

    # Free temporary GDI bitmaps immediately (zero GDI leaks)
    gdi32.DeleteObject.argtypes = [wt.HGDIOBJ]
    gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        gdi32.DeleteObject(hbm_mask)

    return int(hicon) if hicon else 0


class TrayAndHotkeyController:
    """Lightweight native Windows system tray icon + global hotkey controller."""

    def __init__(
        self,
        event_queue: queue.Queue[tuple[str, object]],
        state_provider,
        initial_hotkey: str = "Ctrl+Alt+K",
    ) -> None:
        self._queue = event_queue
        self._state_provider = state_provider
        self._hotkey_label = initial_hotkey
        self._hwnd: int = 0
        self._hicon: int = 0
        self._ready = threading.Event()
        self._thread: threading.Thread | None = None
        self._wndproc_ref = None  # Keep ctypes callback alive for lifetime of window
        self._hotkey_registered = False

    @property
    def hotkey_registered(self) -> bool:
        return self._hotkey_registered

    def start(self) -> None:
        if not IS_WINDOWS:
            return
        self._thread = threading.Thread(
            target=self._run_message_loop,
            name="FinanceTracker-TrayHotkey",
            daemon=True,
        )
        self._thread.start()
        self._ready.wait(timeout=2.0)

    def update_hotkey(self, hotkey_label: str) -> None:
        self._hotkey_label = hotkey_label
        if IS_WINDOWS and self._hwnd:
            try:
                user32 = ctypes.windll.user32
                user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
                user32.PostMessageW(self._hwnd, WM_UPDATE_HOTKEY, 0, 0)
            except Exception:
                pass

    def stop(self) -> None:
        if IS_WINDOWS and self._hwnd:
            try:
                user32 = ctypes.windll.user32
                user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
                user32.PostMessageW(self._hwnd, WM_CLOSE, 0, 0)
            except Exception:
                pass
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def _register_current_hotkey(self, hwnd: int) -> None:
        user32 = ctypes.windll.user32
        user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wt.BOOL
        user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
        user32.RegisterHotKey.restype = wt.BOOL

        if self._hotkey_registered:
            user32.UnregisterHotKey(hwnd, HOTKEY_ID)
            self._hotkey_registered = False

        mods, vk = HOTKEY_LOOKUP.get(self._hotkey_label, (0, 0))
        if mods and vk:
            ok = bool(user32.RegisterHotKey(hwnd, HOTKEY_ID, mods | MOD_NOREPEAT, vk))
            self._hotkey_registered = ok

    def _show_popup_menu(self, hwnd: int) -> None:
        user32 = ctypes.windll.user32
        user32.CreatePopupMenu.restype = wt.HMENU
        user32.AppendMenuW.argtypes = [wt.HMENU, wt.UINT, ULONG_PTR, wt.LPCWSTR]
        user32.AppendMenuW.restype = wt.BOOL
        user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
        user32.GetCursorPos.restype = wt.BOOL
        user32.SetForegroundWindow.argtypes = [wt.HWND]
        user32.TrackPopupMenu.argtypes = [
            wt.HMENU, wt.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.LPVOID
        ]
        user32.TrackPopupMenu.restype = wt.UINT
        user32.DestroyMenu.argtypes = [wt.HMENU]

        state = self._state_provider() if self._state_provider else {}
        visible = bool(state.get("visible", True))
        theme_mode = str(state.get("theme_mode", "dark"))
        pinned = bool(state.get("pin_to_desktop", False))
        locked = bool(state.get("lock_position", False))
        hotkey = str(state.get("hotkey", ""))

        hk_hint = f" ({hotkey})" if hotkey and hotkey != "Kapalı" else ""
        toggle_label = f"Gizle{hk_hint}" if visible else f"Göster{hk_hint}"
        theme_label = "Açık Temaya Geç" if theme_mode == "dark" else "Koyu Temaya Geç"

        hmenu = user32.CreatePopupMenu()
        if not hmenu:
            return
        try:
            user32.AppendMenuW(hmenu, MF_STRING, CMD_TOGGLE, toggle_label)
            user32.AppendMenuW(hmenu, MF_STRING, CMD_REFRESH, "Şimdi Yenile")
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, CMD_TOGGLE_THEME, theme_label)
            user32.AppendMenuW(
                hmenu,
                MF_STRING | (MF_CHECKED if pinned else 0),
                CMD_TOGGLE_TOPMOST,
                "Masaüstüne Sabitle (En Altta)",
            )
            user32.AppendMenuW(
                hmenu,
                MF_STRING | (MF_CHECKED if locked else 0),
                CMD_TOGGLE_LOCK,
                "Konumu Kilitle",
            )
            user32.AppendMenuW(hmenu, MF_STRING, CMD_SETTINGS, "Ayarlar ve Renk Paleti...")
            user32.AppendMenuW(hmenu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(hmenu, MF_STRING, CMD_EXIT, "Çıkış")

            pt = wt.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(
                hmenu,
                TPM_RIGHTALIGN | TPM_BOTTOMALIGN | TPM_RETURNCMD | TPM_NONOTIFY,
                pt.x,
                pt.y,
                0,
                hwnd,
                None,
            )
            if cmd == CMD_TOGGLE:
                self._queue.put(("tray", "toggle"))
            elif cmd == CMD_REFRESH:
                self._queue.put(("tray", "refresh"))
            elif cmd == CMD_TOGGLE_THEME:
                self._queue.put(("tray", "toggle_theme"))
            elif cmd == CMD_TOGGLE_TOPMOST:
                self._queue.put(("tray", "toggle_topmost"))
            elif cmd == CMD_TOGGLE_LOCK:
                self._queue.put(("tray", "toggle_lock"))
            elif cmd == CMD_SETTINGS:
                self._queue.put(("tray", "settings"))
            elif cmd == CMD_EXIT:
                self._queue.put(("tray", "exit"))
        finally:
            user32.DestroyMenu(hmenu)

    def _run_message_loop(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        shell32 = ctypes.windll.shell32

        kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wt.HMODULE
        user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
        user32.RegisterClassExW.restype = wt.ATOM
        user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
        user32.CreateWindowExW.argtypes = [
            wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wt.HWND, wt.HMENU, wt.HINSTANCE, wt.LPVOID,
        ]
        user32.CreateWindowExW.restype = wt.HWND
        user32.DestroyWindow.argtypes = [wt.HWND]
        user32.DestroyIcon.argtypes = [wt.HICON]
        user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
        user32.GetMessageW.restype = wt.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        shell32.Shell_NotifyIconW.argtypes = [wt.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
        shell32.Shell_NotifyIconW.restype = wt.BOOL

        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)

        def _wnd_proc(hwnd, msg, wparam, lparam):
            if msg == WM_TRAYICON:
                event = lparam & 0xFFFF
                if event in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    self._queue.put(("tray", "toggle"))
                    return 0
                if event in (WM_RBUTTONUP, WM_CONTEXTMENU):
                    self._show_popup_menu(hwnd)
                    return 0
            elif msg == WM_HOTKEY and wparam == HOTKEY_ID:
                self._queue.put(("tray", "toggle"))
                return 0
            elif msg == WM_SHOW_EXISTING:
                self._queue.put(("tray", "show"))
                return 0
            elif msg == WM_UPDATE_HOTKEY:
                self._register_current_hotkey(hwnd)
                return 0
            elif msg == WM_CLOSE:
                user32.DestroyWindow(hwnd)
                return 0
            elif msg == WM_DESTROY:
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(_wnd_proc)
        hinst = kernel32.GetModuleHandleW(None)

        wc = _WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
        wc.lpfnWndProc = ctypes.cast(self._wndproc_ref, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = TRAY_WINDOW_CLASS
        user32.RegisterClassExW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            0, TRAY_WINDOW_CLASS, TRAY_WINDOW_TITLE, 0,
            0, 0, 0, 0, None, None, hinst, None,
        )
        if not hwnd:
            self._ready.set()
            return

        self._hwnd = int(hwnd)
        self._hicon = _load_app_tray_icon()

        nid = _NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = WM_TRAYICON
        nid.hIcon = self._hicon
        nid.szTip = f"{APP_NAME} — Tıkla: Göster/Gizle"
        shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid))

        self._register_current_hotkey(hwnd)
        self._ready.set()

        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        # Clean teardown: zero ghost icons, zero leaked handles
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        if self._hotkey_registered:
            user32.UnregisterHotKey(hwnd, HOTKEY_ID)
            self._hotkey_registered = False
        if self._hicon:
            user32.DestroyIcon(self._hicon)
            self._hicon = 0
        self._hwnd = 0
        user32.UnregisterClassW(TRAY_WINDOW_CLASS, hinst)
