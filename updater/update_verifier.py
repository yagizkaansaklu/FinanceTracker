"""Cryptographic SHA-256 verification and pluggable Authenticode signature architecture."""

from __future__ import annotations

import hashlib
import hmac
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

_SHA256_HEX_RE = re.compile(r"^[0-9a-fA-F]{64}$")
_HASH_LINE_RE = re.compile(r"([0-9a-fA-F]{64})")
CHUNK_SIZE = 65536


@dataclass(frozen=True)
class VerificationResult:
    """Result of installer cryptographic and signature verification."""
    ok: bool
    expected_sha256: str
    actual_sha256: str
    signature_checked: bool = False
    signature_valid: bool | None = None
    error_message: str = ""


class AuthenticodeVerifier(ABC):
    """Extensible interface for future Windows Authenticode digital signature verification."""

    @abstractmethod
    def verify_signature(self, file_path: Path) -> tuple[bool, str]:
        """Verify the PE digital signature on file_path. Returns (is_valid, detail)."""


class NoOpAuthenticodeVerifier(AuthenticodeVerifier):
    """Default verifier for open-source unsigned builds (relies on SHA-256 + HTTPS)."""

    def verify_signature(self, file_path: Path) -> tuple[bool, str]:
        return True, "Authenticode doğrulaması henüz etkin değil (SHA-256 etkin)."


class WindowsAuthenticodeVerifier(AuthenticodeVerifier):
    """Ready-to-enable Windows WinVerifyTrust hook for future code-signed releases."""

    def __init__(self, expected_subject: str = "") -> None:
        self.expected_subject = expected_subject

    def verify_signature(self, file_path: Path) -> tuple[bool, str]:
        if not file_path.exists():
            return False, "Doğrulanacak dosya bulunamadı."
        # Future integration point: ctypes.windll.wintrust.WinVerifyTrust with
        # WINTRUST_ACTION_GENERIC_VERIFY_V2 and subject thumbprint matching.
        return False, "Dijital imza sertifikası yapılandırılmamış."


def parse_sha256_text(raw_text: str, expected_filename: str | None = None) -> str:
    """Extract and validate a 64-char SHA-256 hex digest from a .sha256 file."""
    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("SHA-256 kontrol dosyası boş.")

    lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip()]

    # First pass: if filename is specified, prefer a line mentioning that filename
    if expected_filename:
        target_low = expected_filename.lower()
        for ln in lines:
            if target_low in ln.lower():
                match = _HASH_LINE_RE.search(ln)
                if match:
                    return match.group(1).lower()

    # Second pass: accept single bare hash or first valid 64-hex token
    for ln in lines:
        if _SHA256_HEX_RE.match(ln):
            return ln.lower()
        parts = ln.split()
        if parts and _SHA256_HEX_RE.match(parts[0]):
            return parts[0].lower()

    raise ValueError("Geçerli bir SHA-256 özet değeri bulunamadı.")


def compute_file_sha256(file_path: Path) -> str:
    """Compute SHA-256 hash of a file in constant memory (64 KB chunks)."""
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        while True:
            chunk = fh.read(CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def verify_installer_integrity(
    file_path: Path,
    expected_sha256: str,
    authenticode_verifier: AuthenticodeVerifier | None = None,
    require_signature: bool = False,
) -> VerificationResult:
    """Verify downloaded installer via constant-time SHA-256 and optional Authenticode hook."""
    if not file_path.exists() or not file_path.is_file():
        return VerificationResult(
            ok=False,
            expected_sha256=expected_sha256,
            actual_sha256="",
            error_message="İndirilen kurulum dosyası bulunamadı.",
        )

    clean_expected = expected_sha256.strip().lower()
    if not _SHA256_HEX_RE.match(clean_expected):
        return VerificationResult(
            ok=False,
            expected_sha256=clean_expected,
            actual_sha256="",
            error_message="Beklenen SHA-256 değeri geçersiz.",
        )

    actual = compute_file_sha256(file_path)
    if not hmac.compare_digest(actual, clean_expected):
        return VerificationResult(
            ok=False,
            expected_sha256=clean_expected,
            actual_sha256=actual,
            error_message=(
                "SHA-256 doğrulaması başarısız! Dosya bozulmuş veya değiştirilmiş olabilir. "
                "Güvenlik nedeniyle kurulum engellendi."
            ),
        )

    if require_signature and authenticode_verifier is not None:
        sig_ok, sig_msg = authenticode_verifier.verify_signature(file_path)
        if not sig_ok:
            return VerificationResult(
                ok=False,
                expected_sha256=clean_expected,
                actual_sha256=actual,
                signature_checked=True,
                signature_valid=False,
                error_message=f"Dijital imza doğrulanamadı: {sig_msg}",
            )
        return VerificationResult(
            ok=True,
            expected_sha256=clean_expected,
            actual_sha256=actual,
            signature_checked=True,
            signature_valid=True,
        )

    return VerificationResult(
        ok=True,
        expected_sha256=clean_expected,
        actual_sha256=actual,
    )
