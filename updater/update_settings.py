"""User update preferences model persisted inside %APPDATA%\\FinanceTracker\\config.json."""

from __future__ import annotations

from dataclasses import dataclass

MIN_CHECK_INTERVAL_HOURS = 1
MAX_CHECK_INTERVAL_HOURS = 168
DEFAULT_CHECK_INTERVAL_HOURS = 6


@dataclass
class UpdatePreferences:
    """Independent user-controlled update preferences.

    Defaults per policy:
    - auto_check: True (check on startup & periodically in background)
    - auto_download: False (never auto-install; user confirmation always required)
    - show_notifications: True
    - include_beta: False (only stable releases)
    """

    auto_check: bool = True
    auto_download: bool = False
    show_notifications: bool = True
    include_beta: bool = False
    check_interval_hours: int = DEFAULT_CHECK_INTERVAL_HOURS
    skipped_version: str = ""

    def to_dict(self) -> dict[str, object]:
        return {
            "auto_check": self.auto_check,
            "auto_download": self.auto_download,
            "show_notifications": self.show_notifications,
            "include_beta": self.include_beta,
            "check_interval_hours": self.check_interval_hours,
            "skipped_version": self.skipped_version,
        }

    @classmethod
    def from_dict(cls, raw: object) -> UpdatePreferences:
        prefs = cls()
        if not isinstance(raw, dict):
            return prefs

        for field_name in ("auto_check", "auto_download", "show_notifications", "include_beta"):
            val = raw.get(field_name)
            if isinstance(val, bool):
                setattr(prefs, field_name, val)

        interval = raw.get("check_interval_hours")
        if isinstance(interval, (int, float)) and not isinstance(interval, bool):
            prefs.check_interval_hours = max(
                MIN_CHECK_INTERVAL_HOURS,
                min(MAX_CHECK_INTERVAL_HOURS, int(interval)),
            )

        skipped = raw.get("skipped_version")
        if isinstance(skipped, str) and len(skipped) <= 32:
            prefs.skipped_version = skipped.strip()

        return prefs
