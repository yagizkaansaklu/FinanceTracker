"""High-level background update manager with logging, scheduling, and thread-safe UI events."""

from __future__ import annotations

import logging
import logging.handlers
import os
import queue
import threading
from pathlib import Path

from config.version import APP_NAME, GITHUB_OWNER, GITHUB_REPO

from .update_checker import ReleaseInfo, UpdateCheckResult, check_for_updates
from .update_downloader import DownloadResult, download_and_verify_release
from .update_installer import InstallLaunchResult, launch_installer_and_prepare_exit
from .update_settings import UpdatePreferences


def _create_updater_logger() -> logging.Logger:
    logger = logging.getLogger("FinanceTracker.Updater")
    if logger.handlers:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        appdata = os.environ.get("APPDATA")
        log_dir = (Path(appdata) if appdata else (Path.home() / ".config")) / APP_NAME
        log_dir.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(
            log_dir / "updater.log",
            maxBytes=128 * 1024,
            backupCount=1,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
        logger.addHandler(handler)
    except Exception:
        logger.addHandler(logging.NullHandler())
    return logger


class UpdateManager:
    """Coordinates non-blocking background update checks, downloads, and safe installation."""

    def __init__(
        self,
        event_queue: queue.Queue[tuple[str, object]],
        prefs_provider,
        owner: str = GITHUB_OWNER,
        repo: str = GITHUB_REPO,
    ) -> None:
        self._queue = event_queue
        self._prefs_provider = prefs_provider
        self._owner = owner
        self._repo = repo
        self._logger = _create_updater_logger()

        self._check_lock = threading.Lock()
        self._checking = False
        self._downloading = False
        self._cancel_event = threading.Event()
        self._stop_event = threading.Event()
        self._timer: threading.Timer | None = None

        self.last_result: UpdateCheckResult | None = None
        self.ready_download: tuple[ReleaseInfo, DownloadResult] | None = None

    def _prefs(self) -> UpdatePreferences:
        return self._prefs_provider()

    def start_background_schedule(self, startup_delay_seconds: float = 4.0) -> None:
        """Schedule non-blocking startup check (if enabled) and periodic re-checks."""
        prefs = self._prefs()
        if not prefs.auto_check:
            self._logger.info("Otomatik güncelleme kontrolü kullanıcı tarafından kapalı.")
            return
        self._schedule_next_check(startup_delay_seconds)

    def _schedule_next_check(self, delay_seconds: float) -> None:
        if self._stop_event.is_set():
            return
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(delay_seconds, self._periodic_check_trigger)
        self._timer.daemon = True
        self._timer.name = "FinanceTracker-UpdateTimer"
        self._timer.start()

    def _periodic_check_trigger(self) -> None:
        if self._stop_event.is_set():
            return
        prefs = self._prefs()
        if prefs.auto_check:
            self.check_async(manual=False)
            self._schedule_next_check(prefs.check_interval_hours * 3600.0)

    def stop(self) -> None:
        self._stop_event.set()
        self._cancel_event.set()
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None

    def check_async(self, manual: bool = False) -> bool:
        """Start a background update check without ever blocking the GUI thread."""
        with self._check_lock:
            if self._checking:
                return False
            self._checking = True

        t = threading.Thread(
            target=self._run_check_worker,
            args=(manual,),
            name="FinanceTracker-UpdateCheck",
            daemon=True,
        )
        t.start()
        return True

    def _run_check_worker(self, manual: bool) -> None:
        try:
            prefs = self._prefs()
            self._logger.info(
                "Güncelleme kontrolü başlatıldı (manual=%s, beta=%s)",
                manual,
                prefs.include_beta,
            )
            result = check_for_updates(
                include_beta=prefs.include_beta,
                owner=self._owner,
                repo=self._repo,
            )
            self.last_result = result
            self._logger.info("Kontrol sonucu: status=%s error=%s", result.status, result.error_message)

            if result.status == "update_available" and result.release is not None:
                rel = result.release
                # Skip notifications for explicitly skipped version during background checks
                if not manual and prefs.skipped_version == str(rel.version):
                    self._logger.info("Sürüm %s kullanıcı tarafından atlanmış.", rel.version)
                    return

                # Optional auto-download (NEVER auto-installs — user confirmation always required!)
                if not manual and prefs.auto_download:
                    self._logger.info("Yeni sürüm %s arka planda indiriliyor (kurulum onay bekleyecek).", rel.version)
                    dl = download_and_verify_release(
                        rel,
                        cancel_event=self._stop_event,
                        owner=self._owner,
                        repo=self._repo,
                    )
                    if dl.ok:
                        self.ready_download = (rel, dl)
                        if prefs.show_notifications:
                            self._queue.put(("update_ready", (rel, dl)))
                        return
                    else:
                        self._logger.warning("Otomatik indirme başarısız: %s", dl.error_message)

                if manual or prefs.show_notifications:
                    self._queue.put(("update_check", (manual, result)))
            elif manual:
                self._queue.put(("update_check", (True, result)))
        finally:
            with self._check_lock:
                self._checking = False

    def download_async(self, release: ReleaseInfo) -> bool:
        """Download and verify a release installer in a background thread."""
        if self._downloading:
            return False
        self._downloading = True
        self._cancel_event.clear()

        t = threading.Thread(
            target=self._run_download_worker,
            args=(release,),
            name="FinanceTracker-UpdateDownload",
            daemon=True,
        )
        t.start()
        return True

    def cancel_download(self) -> None:
        self._cancel_event.set()

    def _run_download_worker(self, release: ReleaseInfo) -> None:
        try:
            self._logger.info("İndirme başlatıldı: %s", release.installer_name)

            def _on_progress(downloaded: int, total: int, percent: float) -> None:
                self._queue.put(("update_progress", (downloaded, total, percent)))

            result = download_and_verify_release(
                release,
                cancel_event=self._cancel_event,
                progress_callback=_on_progress,
                owner=self._owner,
                repo=self._repo,
            )
            if result.ok:
                self.ready_download = (release, result)
                self._logger.info("İndirme ve SHA-256 doğrulaması başarılı: %s", result.installer_path)
            else:
                self._logger.warning("İndirme/doğrulama tamamlanamadı: %s", result.error_message)
            self._queue.put(("update_download_done", (release, result)))
        finally:
            self._downloading = False

    def install_verified_update(self, download_result: DownloadResult) -> InstallLaunchResult:
        """Launch Inno Setup helper ONLY after explicit user confirmation."""
        if not download_result.ok or download_result.installer_path is None:
            return InstallLaunchResult(ok=False, error_message="Doğrulanmış kurulum dosyası hazır değil.")
        res = launch_installer_and_prepare_exit(
            installer_path=download_result.installer_path,
            expected_sha256=download_result.expected_sha256,
        )
        if res.ok:
            self._logger.info("Güncelleme kurulum yardımcısı başlatıldı: %s", res.helper_script)
        else:
            self._logger.warning("Kurulum başlatılamadı: %s", res.error_message)
        return res
