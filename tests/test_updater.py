"""Comprehensive unit & integration tests for FinanceTracker versioning & auto-update system."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from finance_tracker.config import AppConfig, load_config, save_config
from updater.update_checker import ReleaseInfo, check_for_updates, select_latest_release
from updater.update_downloader import download_and_verify_release
from updater.update_installer import launch_installer_and_prepare_exit
from updater.update_settings import UpdatePreferences
from updater.update_verifier import (
    WindowsAuthenticodeVerifier,
    compute_file_sha256,
    parse_sha256_text,
    verify_installer_integrity,
)
from updater.version_manager import is_newer_version, parse_version

TEST_OWNER = "demo-org"
TEST_REPO = "FinanceTracker"


class _FakeHTTPResponse:
    def __init__(self, body: bytes, status: int = 200, headers: dict[str, str] | None = None) -> None:
        self._buf = io.BytesIO(body)
        self.status = status
        self.headers = headers or {"Content-Length": str(len(body))}

    def read(self, amt: int = -1) -> bytes:
        return self._buf.read(amt)

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _FakeOpener:
    """Deterministic in-memory HTTPS opener for offline updater tests."""

    def __init__(self, routes: dict[str, bytes | Exception]) -> None:
        self._routes = routes

    def open(self, req, timeout=10):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        if url not in self._routes:
            raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
        val = self._routes[url]
        if isinstance(val, Exception):
            raise val
        return _FakeHTTPResponse(val)


def _make_release_json(
    tag: str,
    draft: bool = False,
    prerelease: bool = False,
    owner: str = TEST_OWNER,
    repo: str = TEST_REPO,
    asset_host_override: str | None = None,
) -> dict[str, object]:
    ver = tag.lstrip("v")
    inst_name = f"FinanceTracker_Setup_v{ver}.exe"
    chk_name = f"{inst_name}.sha256"
    base = asset_host_override or f"https://github.com/{owner}/{repo}/releases/download/{tag}"
    return {
        "tag_name": tag,
        "name": f"FinanceTracker {tag}",
        "draft": draft,
        "prerelease": prerelease,
        "published_at": "2026-12-12T10:00:00Z",
        "html_url": f"https://github.com/{owner}/{repo}/releases/tag/{tag}",
        "body": "## Yenilikler\n- Otomatik güncelleme eklendi\n## Hata Düzeltmeleri\n- Win+D hatası giderildi\n",
        "assets": [
            {
                "name": inst_name,
                "size": 1024,
                "browser_download_url": f"{base}/{inst_name}",
            },
            {
                "name": chk_name,
                "size": 96,
                "browser_download_url": f"{base}/{chk_name}",
            },
        ],
    }


class TestSemanticVersioning(unittest.TestCase):
    def test_semver_ordering_1_10_over_1_9_and_prereleases(self) -> None:
        self.assertTrue(is_newer_version("1.10.0", "1.9.0"))
        self.assertTrue(is_newer_version("v2.0.0", "1.99.99"))
        self.assertFalse(is_newer_version("1.0.0", "1.0.0"))
        self.assertFalse(is_newer_version("1.9.0", "1.10.0"))
        # Stable release > pre-release of same X.Y.Z
        self.assertTrue(is_newer_version("1.2.0", "1.2.0-beta.1"))
        self.assertTrue(is_newer_version("1.2.0-beta.2", "1.2.0-beta.1"))
        with self.assertRaises(ValueError):
            parse_version("not-a-version")


class TestGitHubUpdateChecker(unittest.TestCase):
    def test_scenario_1_new_version_found_and_filters_draft_prerelease(self) -> None:
        payload = [
            _make_release_json("v1.3.0", draft=True),
            _make_release_json("v1.2.0-beta.1", prerelease=True),
            _make_release_json("v1.10.0"),
            _make_release_json("v1.9.0"),
        ]
        api_url = f"https://api.github.com/repos/{TEST_OWNER}/{TEST_REPO}/releases?per_page=15"
        opener = _FakeOpener({api_url: json.dumps(payload).encode("utf-8")})

        res = check_for_updates(
            include_beta=False,
            current_version=parse_version("1.9.0"),
            owner=TEST_OWNER,
            repo=TEST_REPO,
            opener=opener,
        )
        self.assertEqual(res.status, "update_available")
        self.assertIsNotNone(res.release)
        self.assertEqual(str(res.release.version), "1.10.0")
        self.assertIn("Otomatik güncelleme eklendi", res.release.highlights)
        self.assertIn("Win+D hatası giderildi", res.release.fixes)

        # Beta toggle picks pre-release when newer than current
        beta_pick = select_latest_release(
            [_make_release_json("v1.2.0-beta.1", prerelease=True)],
            current_version=parse_version("1.0.0"),
            owner=TEST_OWNER,
            repo=TEST_REPO,
            include_beta=True,
        )
        self.assertIsNotNone(beta_pick)
        self.assertTrue(beta_pick.is_prerelease)

    def test_rejects_foreign_repo_asset_urls(self) -> None:
        evil = _make_release_json("v2.0.0", asset_host_override="https://evil.example.com/dl")
        picked = select_latest_release(
            [evil],
            current_version=parse_version("1.0.0"),
            owner=TEST_OWNER,
            repo=TEST_REPO,
        )
        self.assertIsNone(picked)

    def test_scenario_2_app_is_up_to_date(self) -> None:
        api_url = f"https://api.github.com/repos/{TEST_OWNER}/{TEST_REPO}/releases?per_page=15"
        opener = _FakeOpener({api_url: json.dumps([_make_release_json("v1.0.0")]).encode("utf-8")})
        res = check_for_updates(
            current_version=parse_version("1.0.0"),
            owner=TEST_OWNER,
            repo=TEST_REPO,
            opener=opener,
        )
        self.assertEqual(res.status, "up_to_date")
        self.assertIsNone(res.release)

    def test_scenario_3_no_internet_connection(self) -> None:
        api_url = f"https://api.github.com/repos/{TEST_OWNER}/{TEST_REPO}/releases?per_page=15"
        opener = _FakeOpener({api_url: urllib.error.URLError("offline")})
        res = check_for_updates(
            current_version=parse_version("1.0.0"),
            owner=TEST_OWNER,
            repo=TEST_REPO,
            opener=opener,
        )
        self.assertEqual(res.status, "error")
        self.assertIn("İnternet", res.error_message)

    def test_scenario_4_github_api_error(self) -> None:
        api_url = f"https://api.github.com/repos/{TEST_OWNER}/{TEST_REPO}/releases?per_page=15"
        opener = _FakeOpener({api_url: urllib.error.HTTPError(api_url, 403, "Rate Limit", {}, None)})
        res = check_for_updates(
            current_version=parse_version("1.0.0"),
            owner=TEST_OWNER,
            repo=TEST_REPO,
            opener=opener,
        )
        self.assertEqual(res.status, "error")
        self.assertIn("limit", res.error_message.lower())


class TestDownloadVerifyAndInstall(unittest.TestCase):
    def _sample_release(self, version: str = "1.1.0") -> ReleaseInfo:
        entry = _make_release_json(f"v{version}")
        rel = select_latest_release([entry], parse_version("1.0.0"), owner=TEST_OWNER, repo=TEST_REPO)
        assert rel is not None
        return rel

    def test_scenario_5_download_failure_and_cancellation(self) -> None:
        rel = self._sample_release()
        with tempfile.TemporaryDirectory() as tmp:
            # Connection failure during installer download
            opener_fail = _FakeOpener({
                rel.checksum_url: f"{'a' * 64}  {rel.installer_name}\n".encode("utf-8"),
                rel.installer_url: urllib.error.URLError("connection reset"),
            })
            res = download_and_verify_release(
                rel,
                download_dir=Path(tmp),
                owner=TEST_OWNER,
                repo=TEST_REPO,
                opener=opener_fail,
            )
            self.assertFalse(res.ok)
            self.assertEqual(list(Path(tmp).glob("*.part")), [])

            # User cancellation
            cancel_ev = threading.Event()
            cancel_ev.set()
            res_cancel = download_and_verify_release(
                rel,
                cancel_event=cancel_ev,
                download_dir=Path(tmp),
                owner=TEST_OWNER,
                repo=TEST_REPO,
                opener=opener_fail,
            )
            self.assertFalse(res_cancel.ok)
            self.assertTrue(res_cancel.cancelled)

    def test_scenario_6_sha256_verification_failure_blocks_install(self) -> None:
        rel = self._sample_release()
        fake_exe = b"MZ-tampered-installer-payload"
        wrong_hash = "0" * 64
        opener = _FakeOpener({
            rel.checksum_url: f"{wrong_hash}  {rel.installer_name}\n".encode("utf-8"),
            rel.installer_url: fake_exe,
        })
        with tempfile.TemporaryDirectory() as tmp:
            res = download_and_verify_release(
                rel,
                download_dir=Path(tmp),
                owner=TEST_OWNER,
                repo=TEST_REPO,
                opener=opener,
            )
            self.assertFalse(res.ok)
            self.assertIn("SHA-256", res.error_message)
            # Tampered file MUST be deleted immediately
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_scenario_7_user_declines_or_skips_update(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = AppConfig()
            self.assertTrue(cfg.updates.auto_check)
            self.assertFalse(cfg.updates.auto_download)
            self.assertFalse(cfg.updates.include_beta)
            # User skips v1.1.0 -> persisted cleanly
            cfg.updates.skipped_version = "1.1.0"
            self.assertTrue(save_config(cfg, cfg_path))
            reloaded = load_config(cfg_path)
            self.assertEqual(reloaded.updates.skipped_version, "1.1.0")

    def test_scenario_8_9_10_successful_download_install_helper_and_settings_preserved(self) -> None:
        rel = self._sample_release("1.1.0")
        fake_exe = b"MZ-valid-inno-setup-installer-bytes" * 64
        real_hash = hashlib.sha256(fake_exe).hexdigest()
        self.assertEqual(parse_sha256_text(f"{real_hash}  {rel.installer_name}", rel.installer_name), real_hash)

        progress_events: list[tuple[int, int, float]] = []
        opener = _FakeOpener({
            rel.checksum_url: f"{real_hash}  {rel.installer_name}\n".encode("utf-8"),
            rel.installer_url: fake_exe,
        })

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            appdata_cfg = tmp_root / "appdata" / "FinanceTracker" / "config.json"
            dl_dir = tmp_root / "local_updates"

            # Save user settings BEFORE update
            user_cfg = AppConfig(
                theme_mode="light",
                selected_codes=["GRA", "USD"],
                refresh_seconds=15,
                updates=UpdatePreferences(auto_check=True, auto_download=False, include_beta=True),
            )
            self.assertTrue(save_config(user_cfg, appdata_cfg))

            # Download & verify SHA-256
            dl = download_and_verify_release(
                rel,
                progress_callback=lambda d, t, p: progress_events.append((d, t, p)),
                download_dir=dl_dir,
                owner=TEST_OWNER,
                repo=TEST_REPO,
                opener=opener,
            )
            self.assertTrue(dl.ok)
            self.assertIsNotNone(dl.installer_path)
            self.assertEqual(compute_file_sha256(dl.installer_path), real_hash)
            self.assertGreaterEqual(len(progress_events), 1)

            # Dev-mode safety guard: refuses to launch EXE installer when not frozen
            dev_guard = launch_installer_and_prepare_exit(dl.installer_path, real_hash)
            self.assertFalse(dev_guard.ok)
            self.assertTrue(dev_guard.is_dev_mode)

            # Frozen-mode helper preparation (without spawning real process in unit test)
            inst_res = launch_installer_and_prepare_exit(
                dl.installer_path,
                real_hash,
                allow_in_dev_mode=True,
                spawn_process=False,
            )
            self.assertTrue(inst_res.ok)
            self.assertIsNotNone(inst_res.helper_script)
            helper_text = inst_res.helper_script.read_text(encoding="utf-8")
            self.assertIn("/SILENT", helper_text)
            self.assertIn("/RESTARTAPPLICATIONS", helper_text)
            self.assertNotIn("APPDATA", helper_text)

            # Future Authenticode verifier hook works cleanly when required
            sig_check = verify_installer_integrity(
                dl.installer_path,
                real_hash,
                authenticode_verifier=WindowsAuthenticodeVerifier(),
                require_signature=True,
            )
            self.assertFalse(sig_check.ok)
            self.assertTrue(sig_check.signature_checked)

            # Scenario 9: User settings in %APPDATA%\FinanceTracker remain 100% preserved
            post_cfg = load_config(appdata_cfg)
            self.assertEqual(post_cfg.theme_mode, "light")
            self.assertEqual(post_cfg.selected_codes, ["GRA", "USD"])
            self.assertEqual(post_cfg.refresh_seconds, 15)
            self.assertTrue(post_cfg.updates.include_beta)

            # Scenario 10: App relaunches at new version v1.1.0 -> now up-to-date
            api_url = f"https://api.github.com/repos/{TEST_OWNER}/{TEST_REPO}/releases?per_page=15"
            post_opener = _FakeOpener({api_url: json.dumps([_make_release_json("v1.1.0")]).encode("utf-8")})
            post_check = check_for_updates(
                current_version=parse_version("1.1.0"),
                owner=TEST_OWNER,
                repo=TEST_REPO,
                opener=post_opener,
            )
            self.assertEqual(post_check.status, "up_to_date")


class TestUpdateDialogsSmoke(unittest.TestCase):
    def test_update_dialogs_and_settings_tab_render_cleanly(self) -> None:
        from finance_tracker.ui_widget import FinanceTrackerApp

        app = FinanceTrackerApp(entry_script=ROOT / "FinanceTracker.pyw")
        try:
            app._poller.stop()
            app._updater.stop()

            # Open Settings -> Güncellemeler tab
            app.open_settings()
            app._settings_win._select_tab("updates")
            app.root.update_idletasks()
            self.assertTrue(app._settings_win.winfo_exists())
            app._settings_win.destroy()

            # Show UpdateNotificationDialog
            entry = _make_release_json("v1.2.0")
            rel = select_latest_release([entry], parse_version("1.0.0"), owner=TEST_OWNER, repo=TEST_REPO)
            assert rel is not None
            app._show_update_notification(rel)
            app.root.update_idletasks()
            self.assertIsNotNone(app._update_dialog)
            app._update_dialog.destroy()

            # Show UpdateProgressDialog
            app._start_update_download(rel)
            app._updater.cancel_download()
            app.root.update_idletasks()
            self.assertIsNotNone(app._progress_dialog)
            app._progress_dialog.update_progress(512 * 1024, 1024 * 1024, 50.0)
            app._progress_dialog.destroy()
        finally:
            app.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
