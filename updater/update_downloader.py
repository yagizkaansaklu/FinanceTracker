"""Secure HTTPS chunked update downloader with cancellation and SHA-256 verification."""

from __future__ import annotations

import os
import ssl
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from config.version import (
    ALLOWED_DOWNLOAD_HOSTS,
    APP_NAME,
    APP_VERSION,
    CHECKSUM_ASSET_EXT,
    GITHUB_OWNER,
    GITHUB_REPO,
    INSTALLER_ASSET_EXT,
    github_release_download_prefix,
)

from .update_checker import ReleaseInfo
from .update_verifier import (
    AuthenticodeVerifier,
    VerificationResult,
    parse_sha256_text,
    verify_installer_integrity,
)

DOWNLOAD_TIMEOUT_SECONDS = 15
DOWNLOAD_CHUNK_BYTES = 65536
MAX_INSTALLER_BYTES = 250 * 1024 * 1024  # 250 MB hard cap
MAX_CHECKSUM_BYTES = 8 * 1024  # 8 KB hard cap

ProgressCallback = Callable[[int, int, float], None]  # (downloaded, total, percent)


@dataclass(frozen=True)
class DownloadResult:
    """Outcome of downloading and cryptographically verifying a release installer."""
    ok: bool
    cancelled: bool = False
    installer_path: Path | None = None
    expected_sha256: str = ""
    verification: VerificationResult | None = None
    error_message: str = ""


class _StrictGitHubDownloadRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Allow HTTPS redirects strictly to official GitHub release asset CDN hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urllib.parse.urlparse(newurl)
        host = (parsed.hostname or "").lower()
        if parsed.scheme != "https" or host not in ALLOWED_DOWNLOAD_HOSTS:
            raise urllib.error.URLError(f"Güvenlik engeli: İzin verilmeyen yönlendirme ({host})")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _create_ssl_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _build_download_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_create_ssl_context()),
        _StrictGitHubDownloadRedirectHandler(),
    )


def get_updates_cache_dir() -> Path:
    """Return local cache dir for update installers (%LOCALAPPDATA%\\FinanceTracker\\updates).

    Kept separate from %APPDATA%\\FinanceTracker user config so user data is never touched.
    """
    local_app = os.environ.get("LOCALAPPDATA")
    base = Path(local_app) if local_app else (Path.home() / ".cache")
    return base / APP_NAME / "updates"


def _validate_asset_url(url: str, expected_ext: str, owner: str, repo: str) -> None:
    parsed = urllib.parse.urlparse(url)
    prefix = github_release_download_prefix(owner, repo).lower()
    if parsed.scheme != "https" or not url.lower().startswith(prefix):
        raise ValueError("İndirme bağlantısı beklenen GitHub deposuna ait değil.")
    if not parsed.path.lower().endswith(expected_ext):
        raise ValueError(f"Beklenmeyen dosya türü: {parsed.path}")


def _safe_filename(name: str, expected_ext: str) -> str:
    clean = Path(name).name
    if not clean or "/" in clean or "\\" in clean or ".." in clean:
        raise ValueError("Geçersiz dosya adı.")
    if not clean.lower().endswith(expected_ext):
        raise ValueError("Beklenmeyen dosya uzantısı.")
    return clean


def download_and_verify_release(
    release: ReleaseInfo,
    cancel_event: threading.Event | None = None,
    progress_callback: ProgressCallback | None = None,
    download_dir: Path | None = None,
    owner: str = GITHUB_OWNER,
    repo: str = GITHUB_REPO,
    opener: urllib.request.OpenerDirector | None = None,
    authenticode_verifier: AuthenticodeVerifier | None = None,
    require_signature: bool = False,
) -> DownloadResult:
    """Download installer + .sha256 over HTTPS, verify SHA-256, and reject corrupted files."""
    cancel = cancel_event or threading.Event()
    client = opener or _build_download_opener()

    try:
        _validate_asset_url(release.installer_url, INSTALLER_ASSET_EXT, owner, repo)
        _validate_asset_url(release.checksum_url, CHECKSUM_ASSET_EXT, owner, repo)
        safe_name = _safe_filename(release.installer_name, INSTALLER_ASSET_EXT)
    except ValueError as exc:
        return DownloadResult(ok=False, error_message=str(exc))

    target_dir = download_dir or get_updates_cache_dir()
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return DownloadResult(ok=False, error_message=f"İndirme klasörü oluşturulamadı: {exc}")

    final_path = target_dir / safe_name
    part_path = target_dir / f"{safe_name}.part"

    def _cleanup_file(path: Path) -> None:
        try:
            if path.exists():
                path.unlink()
        except OSError:
            pass

    # Step 1: Download & parse expected SHA-256 checksum first
    try:
        chk_req = urllib.request.Request(
            release.checksum_url,
            headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"},
            method="GET",
        )
        with client.open(chk_req, timeout=DOWNLOAD_TIMEOUT_SECONDS) as resp:
            chk_raw = resp.read(MAX_CHECKSUM_BYTES + 1)
            if len(chk_raw) > MAX_CHECKSUM_BYTES:
                return DownloadResult(ok=False, error_message="SHA-256 dosyası beklenenden büyük.")
        expected_hash = parse_sha256_text(
            chk_raw.decode("utf-8", errors="strict"),
            expected_filename=safe_name,
        )
    except Exception as exc:
        return DownloadResult(
            ok=False,
            error_message=f"SHA-256 kontrol dosyası alınamadı: {exc}",
        )

    if cancel.is_set():
        return DownloadResult(ok=False, cancelled=True, error_message="İndirme iptal edildi.")

    # Step 2: Stream installer to .part file with live progress & cancel support
    downloaded = 0
    try:
        inst_req = urllib.request.Request(
            release.installer_url,
            headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}"},
            method="GET",
        )
        with client.open(inst_req, timeout=DOWNLOAD_TIMEOUT_SECONDS) as resp:
            hdr_len = resp.headers.get("Content-Length") if resp.headers else None
            total = int(hdr_len) if (hdr_len and hdr_len.isdigit()) else release.installer_size
            if total > MAX_INSTALLER_BYTES:
                return DownloadResult(ok=False, error_message="Kurulum dosyası güvenlik boyut sınırını aşıyor.")

            with part_path.open("wb") as out_fh:
                while True:
                    if cancel.is_set():
                        out_fh.close()
                        _cleanup_file(part_path)
                        return DownloadResult(
                            ok=False,
                            cancelled=True,
                            error_message="İndirme kullanıcı tarafından iptal edildi.",
                        )
                    chunk = resp.read(DOWNLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    downloaded += len(chunk)
                    if downloaded > MAX_INSTALLER_BYTES:
                        out_fh.close()
                        _cleanup_file(part_path)
                        return DownloadResult(
                            ok=False,
                            error_message="İndirilen dosya güvenlik boyut sınırını aştı.",
                        )
                    out_fh.write(chunk)
                    if progress_callback is not None:
                        pct = (downloaded / total * 100.0) if total > 0 else 0.0
                        progress_callback(downloaded, total, min(100.0, pct))
    except urllib.error.URLError:
        _cleanup_file(part_path)
        return DownloadResult(ok=False, error_message="İndirme sırasında bağlantı kesildi.")
    except Exception as exc:
        _cleanup_file(part_path)
        return DownloadResult(ok=False, error_message=f"İndirme başarısız: {exc}")

    if downloaded <= 0:
        _cleanup_file(part_path)
        return DownloadResult(ok=False, error_message="İndirilen kurulum dosyası boş.")

    # Step 3: Mandatory SHA-256 verification BEFORE committing file or allowing install
    verification = verify_installer_integrity(
        part_path,
        expected_sha256=expected_hash,
        authenticode_verifier=authenticode_verifier,
        require_signature=require_signature,
    )
    if not verification.ok:
        _cleanup_file(part_path)
        return DownloadResult(
            ok=False,
            expected_sha256=expected_hash,
            verification=verification,
            error_message=verification.error_message,
        )

    try:
        os.replace(part_path, final_path)
    except OSError as exc:
        _cleanup_file(part_path)
        return DownloadResult(ok=False, error_message=f"Kurulum dosyası hazırlanamadı: {exc}")

    return DownloadResult(
        ok=True,
        installer_path=final_path,
        expected_sha256=expected_hash,
        verification=verification,
    )
