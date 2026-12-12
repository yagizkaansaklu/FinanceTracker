"""FinanceTracker modular update checking, verification, download, and installation package."""

from .manager import UpdateManager
from .update_checker import ReleaseInfo, UpdateCheckResult, check_for_updates
from .update_settings import UpdatePreferences
from .version_manager import SemanticVersion, get_current_version, is_newer_version, parse_version

__all__ = [
    "ReleaseInfo",
    "SemanticVersion",
    "UpdateCheckResult",
    "UpdateManager",
    "UpdatePreferences",
    "check_for_updates",
    "get_current_version",
    "is_newer_version",
    "parse_version",
]
