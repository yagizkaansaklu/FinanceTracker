"""GitHub Releases API update checker (public API, HTTPS-only, zero tokens)."""

from __future__ import annotations

import json
import re
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from datetime import datetime

from config.version import (
    APP_NAME,
    APP_VERSION,
    CHECKSUM_ASSET_EXT,
    GITHUB_API_HOST,
    GITHUB_OWNER,
    GITHUB_REPO,
    INSTALLER_ASSET_EXT,
    INSTALLER_ASSET_PREFIX,
    github_release_download_prefix,
    github_releases_api_url,
    is_repo_configured,
)

from .version_manager import SemanticVersion, get_current_version, parse_version

REQUEST_TIMEOUT_SECONDS = 10
MAX_API_RESPONSE_BYTES = 512 * 1024  # 512 KB ceiling


@dataclass(frozen=True)
class ReleaseInfo:
    """Validated GitHub Release metadata with verified repo asset URLs."""
    version: SemanticVersion
    tag_name: str
    title: str
    published_at: str
    published_display: str
    body: str
    highlights: tuple[str, ...]
    fixes: tuple[str, ...]
    is_prerelease: bool
    installer_name: str
    installer_url: str
    installer_size: int
    checksum_name: str
    checksum_url: str
    html_url: str


@dataclass(frozen=True)
class UpdateCheckResult:
    """Outcome of a GitHub Releases update check."""
    status: str  # "update_available" | "up_to_date" | "not_configured" | "error"
    current_version: SemanticVersion
    release: ReleaseInfo | None = None
    error_message: str = ""


class _GitHubAPIRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow redirects strictly to HTTPS endpoints on api.github.com."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        if parsed.scheme != "https" or (parsed.hostname or "").lower() != GITHUB_API_HOST:
            raise urllib.error.URLError("Blocked redirect outside api.github.com")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _create_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _build_api_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_create_ssl_context()),
        _GitHubAPIRedirectHandler(),
    )


def _format_published_date(iso_str: str) -> str:
    if not iso_str:
        return "—"
    try:
        dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
        return dt.strftime("%d.%m.%Y")
    except ValueError:
        return iso_str[:10]


def _extract_release_sections(body: str) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Split markdown release notes into highlights (Yenilikler) and fixes (Düzeltmeler)."""
    highlights: list[str] = []
    fixes: list[str] = []
    section = "highlights"

    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        low = line.lower()
        if line.startswith("#") or low.endswith(":"):
            if any(k in low for k in ("düzelt", "fix", "bug", "hata")):
                section = "fixes"
            elif any(k in low for k in ("yenilik", "feature", "added", "new", "eklen", "geliştir")):
                section = "highlights"
            continue
        cleaned = re.sub(r"^[-*•]\s+", "", line).strip()
        if not cleaned:
            continue
        if section == "fixes":
            fixes.append(cleaned)
        else:
            highlights.append(cleaned)

    return tuple(highlights[:12]), tuple(fixes[:12])


def _is_expected_repo_download_url(url: str, owner: str, repo: str) -> bool:
    """Ensure the asset download URL strictly belongs to the configured GitHub repository."""
    if not isinstance(url, str):
        return False
    expected_prefix = github_release_download_prefix(owner, repo).lower()
    parsed = urllib.parse.urlparse(url)
    return (
        parsed.scheme == "https"
        and url.lower().startswith(expected_prefix)
    )


def _parse_release_entry(
    entry: object,
    owner: str,
    repo: str,
    include_beta: bool,
) -> ReleaseInfo | None:
    if not isinstance(entry, dict):
        return None
    if entry.get("draft") is True:
        return None

    is_pre = bool(entry.get("prerelease", False))
    tag_name = entry.get("tag_name")
    if not isinstance(tag_name, str) or not tag_name.strip():
        return None

    try:
        version = parse_version(tag_name)
    except ValueError:
        return None

    if (is_pre or version.is_prerelease) and not include_beta:
        return None

    assets = entry.get("assets")
    if not isinstance(assets, list):
        return None

    installer_asset: dict[str, object] | None = None
    checksum_asset: dict[str, object] | None = None

    for asset in assets:
        if not isinstance(asset, dict):
            continue
        name = asset.get("name")
        dl_url = asset.get("browser_download_url")
        if not isinstance(name, str) or not isinstance(dl_url, str):
            continue
        if not _is_expected_repo_download_url(dl_url, owner, repo):
            continue

        lower_name = name.lower()
        if lower_name.endswith(INSTALLER_ASSET_EXT) and name.startswith(INSTALLER_ASSET_PREFIX):
            installer_asset = asset
        elif lower_name.endswith(CHECKSUM_ASSET_EXT) and name.startswith(INSTALLER_ASSET_PREFIX):
            checksum_asset = asset

    # Require BOTH a valid Windows setup .exe and its .sha256 checksum asset
    if installer_asset is None or checksum_asset is None:
        return None

    # Verify checksum file matches the installer filename (e.g. Setup.exe -> Setup.exe.sha256)
    inst_name = str(installer_asset["name"])
    chk_name = str(checksum_asset["name"])
    if chk_name.lower() != f"{inst_name.lower()}{CHECKSUM_ASSET_EXT}":
        return None

    body = str(entry.get("body") or "").strip()
    highlights, fixes = _extract_release_sections(body)
    published_at = str(entry.get("published_at") or "")
    size_raw = installer_asset.get("size")
    size_bytes = int(size_raw) if isinstance(size_raw, int) and size_raw > 0 else 0

    return ReleaseInfo(
        version=version,
        tag_name=tag_name.strip(),
        title=str(entry.get("name") or f"{APP_NAME} v{version}").strip(),
        published_at=published_at,
        published_display=_format_published_date(published_at),
        body=body,
        highlights=highlights,
        fixes=fixes,
        is_prerelease=(is_pre or version.is_prerelease),
        installer_name=inst_name,
        installer_url=str(installer_asset["browser_download_url"]),
        installer_size=size_bytes,
        checksum_name=chk_name,
        checksum_url=str(checksum_asset["browser_download_url"]),
        html_url=str(entry.get("html_url") or ""),
    )


def select_latest_release(
    releases_payload: object,
    current_version: SemanticVersion,
    owner: str = GITHUB_OWNER,
    repo: str = GITHUB_REPO,
    include_beta: bool = False,
) -> ReleaseInfo | None:
    """Find the highest valid SemVer release strictly newer than current_version."""
    if not isinstance(releases_payload, list):
        raise ValueError("Beklenmeyen GitHub Releases API yanıtı.")

    best: ReleaseInfo | None = None
    for entry in releases_payload:
        info = _parse_release_entry(entry, owner=owner, repo=repo, include_beta=include_beta)
        if info is None:
            continue
        if info.version > current_version:
            if best is None or info.version > best.version:
                best = info
    return best


def check_for_updates(
    include_beta: bool = False,
    current_version: SemanticVersion | None = None,
    owner: str = GITHUB_OWNER,
    repo: str = GITHUB_REPO,
    opener: urllib.request.OpenerDirector | None = None,
) -> UpdateCheckResult:
    """Query public GitHub Releases API for newer FinanceTracker versions."""
    curr = current_version or get_current_version()

    if not is_repo_configured(owner, repo):
        return UpdateCheckResult(
            status="not_configured",
            current_version=curr,
            error_message="GitHub depo bilgisi (config/version.py) henüz yapılandırılmamış.",
        )

    url = github_releases_api_url(owner, repo)
    client = opener or _build_api_opener()
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": f"{APP_NAME}/{APP_VERSION}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        },
        method="GET",
    )

    try:
        with client.open(req, timeout=REQUEST_TIMEOUT_SECONDS) as resp:
            status = getattr(resp, "status", 200)
            if status != 200:
                return UpdateCheckResult(
                    status="error",
                    current_version=curr,
                    error_message=f"GitHub API hatası (HTTP {status}).",
                )
            raw = resp.read(MAX_API_RESPONSE_BYTES + 1)
            if len(raw) > MAX_API_RESPONSE_BYTES:
                return UpdateCheckResult(
                    status="error",
                    current_version=curr,
                    error_message="API yanıtı güvenlik boyut sınırını aştı.",
                )
        payload = json.loads(raw.decode("utf-8"))
        latest = select_latest_release(
            payload,
            current_version=curr,
            owner=owner,
            repo=repo,
            include_beta=include_beta,
        )
        if latest is None:
            return UpdateCheckResult(status="up_to_date", current_version=curr)
        return UpdateCheckResult(
            status="update_available",
            current_version=curr,
            release=latest,
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            msg = "GitHub deposu veya yayın bulunamadı (404)."
        elif exc.code == 403:
            msg = "GitHub API istek limiti aşıldı. Daha sonra tekrar deneyin."
        else:
            msg = f"GitHub API hatası (HTTP {exc.code})."
        return UpdateCheckResult(status="error", current_version=curr, error_message=msg)
    except urllib.error.URLError:
        return UpdateCheckResult(
            status="error",
            current_version=curr,
            error_message="İnternet bağlantısı kurulamadı.",
        )
    except Exception as exc:
        return UpdateCheckResult(
            status="error",
            current_version=curr,
            error_message=f"Güncelleme kontrolü başarısız: {exc}",
        )
