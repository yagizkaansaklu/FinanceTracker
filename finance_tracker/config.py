"""Validated, atomic configuration storage for FinanceTracker."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from updater.update_settings import UpdatePreferences

from .constants import (
    APP_NAME,
    DATA_SOURCE_OPTIONS,
    DEFAULT_ALPHA,
    DEFAULT_DATA_SOURCE,
    DEFAULT_FONT_SIZE,
    DEFAULT_HEIGHT,
    DEFAULT_HOTKEY,
    DEFAULT_REFRESH_SECONDS,
    DEFAULT_SELECTED_CODES,
    DEFAULT_WIDTH,
    HOTKEY_OPTIONS,
    INSTRUMENT_MAP,
    MAX_ALPHA,
    MAX_FONT_SIZE,
    MAX_HEIGHT,
    MAX_REFRESH_SECONDS,
    MAX_WIDTH,
    MIN_ALPHA,
    MIN_FONT_SIZE,
    MIN_HEIGHT,
    MIN_REFRESH_SECONDS,
    MIN_WIDTH,
)
from .themes import DEFAULT_DARK_PALETTE, DEFAULT_LIGHT_PALETTE, sanitize_palette

VALID_HOTKEYS = frozenset(label for label, _, _ in HOTKEY_OPTIONS)
VALID_DATA_SOURCES = frozenset(code for code, _ in DATA_SOURCE_OPTIONS)


def get_config_dir() -> Path:
    """Return per-user configuration directory (%APPDATA%\\FinanceTracker on Windows)."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        base = Path(appdata)
    else:
        base = Path.home() / ".config"
    return base / APP_NAME


def get_config_path() -> Path:
    return get_config_dir() / "config.json"


def _clamp_int(val: object, low: int, high: int, default: int) -> int:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return max(low, min(high, int(val)))
    return default


def _clamp_float(val: object, low: float, high: float, default: float) -> float:
    if isinstance(val, bool):
        return default
    if isinstance(val, (int, float)):
        return max(low, min(high, float(val)))
    return default


@dataclass
class AppConfig:
    """Strongly typed and validated application settings."""

    theme_mode: str = "dark"  # "dark" | "light"
    dark_palette: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_DARK_PALETTE))
    light_palette: dict[str, str] = field(default_factory=lambda: dict(DEFAULT_LIGHT_PALETTE))
    x: int | None = None
    y: int | None = None
    width: int = DEFAULT_WIDTH
    height: int = DEFAULT_HEIGHT
    alpha: float = DEFAULT_ALPHA
    blur_enabled: bool = False
    corner_radius: int = 10
    auto_font_scale: bool = True
    font_size: int = DEFAULT_FONT_SIZE
    compact_rows: bool = False
    show_change: bool = True
    pin_to_desktop: bool = False
    always_on_top: bool = False
    lock_position: bool = False
    start_hidden: bool = False
    refresh_seconds: int = DEFAULT_REFRESH_SECONDS
    data_source: str = DEFAULT_DATA_SOURCE
    hotkey: str = DEFAULT_HOTKEY
    selected_codes: list[str] = field(default_factory=lambda: list(DEFAULT_SELECTED_CODES))
    updates: UpdatePreferences = field(default_factory=UpdatePreferences)

    def active_palette(self) -> dict[str, str]:
        return self.light_palette if self.theme_mode == "light" else self.dark_palette

    def set_active_palette(self, palette: dict[str, str]) -> None:
        if self.theme_mode == "light":
            self.light_palette = sanitize_palette(palette, DEFAULT_LIGHT_PALETTE)
        else:
            self.dark_palette = sanitize_palette(palette, DEFAULT_DARK_PALETTE)

    def to_dict(self) -> dict[str, object]:
        return {
            "theme_mode": self.theme_mode,
            "dark_palette": dict(self.dark_palette),
            "light_palette": dict(self.light_palette),
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "alpha": round(self.alpha, 3),
            "blur_enabled": self.blur_enabled,
            "corner_radius": self.corner_radius,
            "auto_font_scale": self.auto_font_scale,
            "font_size": self.font_size,
            "compact_rows": self.compact_rows,
            "show_change": self.show_change,
            "pin_to_desktop": self.pin_to_desktop,
            "always_on_top": self.always_on_top,
            "lock_position": self.lock_position,
            "start_hidden": self.start_hidden,
            "refresh_seconds": self.refresh_seconds,
            "data_source": self.data_source,
            "hotkey": self.hotkey,
            "selected_codes": list(self.selected_codes),
            "updates": self.updates.to_dict(),
        }

    @classmethod
    def from_dict(cls, raw: object) -> AppConfig:
        cfg = cls()
        if not isinstance(raw, dict):
            return cfg

        mode = raw.get("theme_mode")
        if mode in ("dark", "light"):
            cfg.theme_mode = mode

        cfg.dark_palette = sanitize_palette(raw.get("dark_palette"), DEFAULT_DARK_PALETTE)
        cfg.light_palette = sanitize_palette(raw.get("light_palette"), DEFAULT_LIGHT_PALETTE)

        # Seamless migration for untouched earlier default palettes -> Saf Obsidyen default
        if cfg.dark_palette.get("bg") in ("#16181C", "#24272D", "#111215") and cfg.dark_palette.get("surface") in ("#1E2127", "#2D3139", "#181A1F"):
            cfg.dark_palette = dict(DEFAULT_DARK_PALETTE)
        if cfg.light_palette.get("bg") in ("#F7F7F5", "#ECEFF3") and cfg.light_palette.get("surface") in ("#EFEFED", "#E1E6EC"):
            cfg.light_palette = dict(DEFAULT_LIGHT_PALETTE)

        rx, ry = raw.get("x"), raw.get("y")
        if isinstance(rx, int) and not isinstance(rx, bool) and -32000 <= rx <= 32000:
            cfg.x = rx
        if isinstance(ry, int) and not isinstance(ry, bool) and -32000 <= ry <= 32000:
            cfg.y = ry

        cfg.width = _clamp_int(raw.get("width"), MIN_WIDTH, MAX_WIDTH, DEFAULT_WIDTH)
        cfg.height = _clamp_int(raw.get("height"), MIN_HEIGHT, MAX_HEIGHT, DEFAULT_HEIGHT)
        cfg.alpha = _clamp_float(raw.get("alpha"), MIN_ALPHA, MAX_ALPHA, DEFAULT_ALPHA)
        # Fixed 10px native rounded corners & always-on responsive font scaling
        cfg.corner_radius = 10
        cfg.auto_font_scale = True
        cfg.font_size = _clamp_int(raw.get("font_size"), MIN_FONT_SIZE, MAX_FONT_SIZE, DEFAULT_FONT_SIZE)
        cfg.refresh_seconds = _clamp_int(
            raw.get("refresh_seconds"),
            MIN_REFRESH_SECONDS,
            MAX_REFRESH_SECONDS,
            DEFAULT_REFRESH_SECONDS,
        )

        for bool_field in (
            "blur_enabled",
            "compact_rows",
            "show_change",
            "pin_to_desktop",
            "always_on_top",
            "lock_position",
            "start_hidden",
        ):
            val = raw.get(bool_field)
            if isinstance(val, bool):
                setattr(cfg, bool_field, val)

        # Pinned-to-desktop mode must never float on top of other apps
        if cfg.pin_to_desktop:
            cfg.always_on_top = False

        ds = raw.get("data_source")
        if isinstance(ds, str) and ds in VALID_DATA_SOURCES:
            cfg.data_source = ds

        hk = raw.get("hotkey")
        if isinstance(hk, str) and hk in VALID_HOTKEYS:
            cfg.hotkey = hk

        codes = raw.get("selected_codes")
        if isinstance(codes, list):
            seen: set[str] = set()
            valid_codes: list[str] = []
            for item in codes:
                if isinstance(item, str) and item in INSTRUMENT_MAP and item not in seen:
                    seen.add(item)
                    valid_codes.append(item)
            if valid_codes:
                cfg.selected_codes = valid_codes

        cfg.updates = UpdatePreferences.from_dict(raw.get("updates"))

        return cfg


def load_config(path: Path | None = None) -> AppConfig:
    """Load and validate config from disk; safely falls back to defaults on error."""
    target = path or get_config_path()
    try:
        if not target.exists():
            return AppConfig()
        # Cap config size at 64 KB for safety
        raw_bytes = target.read_bytes()[:65536]
        data = json.loads(raw_bytes.decode("utf-8"))
        return AppConfig.from_dict(data)
    except Exception:
        return AppConfig()


def save_config(cfg: AppConfig, path: Path | None = None) -> bool:
    """Atomically write validated config to disk."""
    target = path or get_config_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(cfg.to_dict(), ensure_ascii=False, indent=2)
        fd, tmp_name = tempfile.mkstemp(prefix="cfg_", suffix=".tmp", dir=str(target.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(payload)
            os.replace(tmp_name, target)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
        return True
    except Exception:
        return False
