"""External Inno Setup update installer helper (never replaces running EXE directly)."""

from __future__ import annotations

import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from config.version import INSTALLER_ASSET_EXT

from .update_verifier import verify_installer_integrity

CREATE_NEW_PROCESS_GROUP = 0x00000200
DETACHED_PROCESS = 0x00000008
CREATE_NO_WINDOW = 0x08000000


@dataclass(frozen=True)
class InstallLaunchResult:
    """Result of preparing and launching the detached Inno Setup helper."""
    ok: bool
    is_dev_mode: bool = False
    helper_script: Path | None = None
    error_message: str = ""


def is_frozen_executable() -> bool:
    """Return True only when running as a packaged EXE (PyInstaller/frozen)."""
    return bool(getattr(sys, "frozen", False))


def _build_helper_script_content(pid: int, installer_path: Path, install_log: Path) -> str:
    """Create a minimal Windows CMD helper that waits for app exit then launches Inno Setup.

    Preserves %APPDATA%\\FinanceTracker completely untouched.
    """
    inst = str(installer_path.resolve())
    log = str(install_log.resolve())
    return (
        "@echo off\r\n"
        "setlocal\r\n"
        f"set TARGET_PID={int(pid)}\r\n"
        "set WAIT_COUNT=0\r\n"
        ":waitloop\r\n"
        "tasklist /FI \"PID eq %TARGET_PID%\" 2>NUL | find /I \"%TARGET_PID%\" >NUL\r\n"
        "if errorlevel 1 goto runsetup\r\n"
        "set /a WAIT_COUNT+=1\r\n"
        "if %WAIT_COUNT% GEQ 25 goto runsetup\r\n"
        "timeout /t 1 /nobreak >NUL\r\n"
        "goto waitloop\r\n"
        ":runsetup\r\n"
        f"start \"\" /wait \"{inst}\" /SP- /SILENT /CLOSEAPPLICATIONS /RESTARTAPPLICATIONS /LOG=\"{log}\"\r\n"
        "endlocal\r\n"
        "exit /b 0\r\n"
    )


def launch_installer_and_prepare_exit(
    installer_path: Path,
    expected_sha256: str,
    allow_in_dev_mode: bool = False,
    spawn_process: bool = True,
) -> InstallLaunchResult:
    """Re-verify installer SHA-256 and spawn a detached helper to run Inno Setup after exit.

    Never executes installers when running from source (development mode), unless
    explicitly overridden in isolated unit tests with spawn_process=False.
    """
    if not is_frozen_executable() and not allow_in_dev_mode:
        return InstallLaunchResult(
            ok=False,
            is_dev_mode=True,
            error_message=(
                "Geliştirme (Python kaynak kodu) ortamında otomatik EXE kurulumu güvenlik "
                "nedeniyle devre dışıdır. Kurulum yalnızca paketlenmiş FinanceTracker EXE "
                "sürümünde çalıştırılır."
            ),
        )

    if installer_path.suffix.lower() != INSTALLER_ASSET_EXT:
        return InstallLaunchResult(
            ok=False,
            error_message="Yalnızca doğrulanmış .exe kurulum dosyaları çalıştırılabilir.",
        )

    # Mandatory final SHA-256 re-verification right before execution
    ver = verify_installer_integrity(installer_path, expected_sha256)
    if not ver.ok:
        return InstallLaunchResult(ok=False, error_message=ver.error_message)

    helper_dir = installer_path.parent
    helper_script = helper_dir / "apply_update.cmd"
    install_log = helper_dir / "inno_setup.log"

    try:
        script_text = _build_helper_script_content(os.getpid(), installer_path, install_log)
        helper_script.write_text(script_text, encoding="utf-8")
    except OSError as exc:
        return InstallLaunchResult(
            ok=False,
            error_message=f"Güncelleme yardımcı betiği oluşturulamadı: {exc}",
        )

    if spawn_process:
        if sys.platform != "win32":
            return InstallLaunchResult(
                ok=False,
                error_message="Inno Setup kurulumu yalnızca Windows'ta desteklenir.",
            )
        try:
            comspec = os.environ.get("COMSPEC", "cmd.exe")
            creation_flags = CREATE_NEW_PROCESS_GROUP | DETACHED_PROCESS | CREATE_NO_WINDOW
            subprocess.Popen(
                [comspec, "/c", str(helper_script)],
                cwd=str(helper_dir),
                close_fds=True,
                creationflags=creation_flags,
            )
        except Exception as exc:
            return InstallLaunchResult(
                ok=False,
                error_message=f"Güncelleme yöneticisi başlatılamadı: {exc}",
            )

    return InstallLaunchResult(ok=True, helper_script=helper_script)
