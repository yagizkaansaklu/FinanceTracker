"""Single source of truth for FinanceTracker version and GitHub Releases configuration."""

from __future__ import annotations

APP_NAME = "FinanceTracker"
APP_VERSION = "1.0.1"

# GitHub Releases repository settings (public repository — no token required)
GITHUB_OWNER = "yagizkaansaklu"
GITHUB_REPO = "FinanceTracker"

INSTALLER_ASSET_PREFIX = "FinanceTracker_Setup_v"
INSTALLER_ASSET_EXT = ".exe"
CHECKSUM_ASSET_EXT = ".sha256"

GITHUB_API_HOST = "api.github.com"
GITHUB_WEB_HOST = "github.com"
ALLOWED_DOWNLOAD_HOSTS = frozenset({
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
    "github-releases.githubusercontent.com",
})


def is_repo_configured(owner: str = GITHUB_OWNER, repo: str = GITHUB_REPO) -> bool:
    """Return True when GITHUB_OWNER and GITHUB_REPO have been set to real values."""
    clean_owner = owner.strip()
    clean_repo = repo.strip()
    if not clean_owner or not clean_repo:
        return False
    if clean_owner.upper() in ("KULLANICI_ADI", "YOUR_USERNAME", "USERNAME", "OWNER"):
        return False
    return True


def github_releases_api_url(owner: str = GITHUB_OWNER, repo: str = GITHUB_REPO) -> str:
    return f"https://{GITHUB_API_HOST}/repos/{owner}/{repo}/releases?per_page=15"


def github_latest_release_api_url(owner: str = GITHUB_OWNER, repo: str = GITHUB_REPO) -> str:
    return f"https://{GITHUB_API_HOST}/repos/{owner}/{repo}/releases/latest"


def github_release_download_prefix(owner: str = GITHUB_OWNER, repo: str = GITHUB_REPO) -> str:
    return f"https://{GITHUB_WEB_HOST}/{owner}/{repo}/releases/download/"
