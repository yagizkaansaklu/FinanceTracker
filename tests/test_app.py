"""Automated tests for FinanceTracker: security, parsing, config, multi-monitor, Win32, and memory stability."""

from __future__ import annotations

import gc
import json
import queue
import sys
import tempfile
import time
import tracemalloc
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from finance_tracker.config import AppConfig, load_config, save_config
from finance_tracker.constants import MAX_WIDTH, MIN_ALPHA
from finance_tracker.data_provider import (
    MarketSnapshot,
    RateQuote,
    _build_opener,
    _http_get_bytes,
    format_change,
    format_tr_number,
    parse_altinkaynak,
    parse_altinkaynak_number,
    parse_tcmb_xml,
    parse_truncgil_api,
    parse_truncgil_v4,
)
from finance_tracker.themes import DEFAULT_DARK_PALETTE, is_valid_hex_color, sanitize_palette
from finance_tracker.win_native import (
    MonitorInfo,
    SingleInstanceGuard,
    TrayAndHotkeyController,
    ensure_position_visible,
    get_monitors,
)


class TestSecurityAndParsing(unittest.TestCase):
    def test_blocks_non_https_and_unknown_hosts(self) -> None:
        opener = _build_opener()
        with self.assertRaises(ValueError):
            _http_get_bytes("http://finance.truncgil.com/api/today.json", opener)
        with self.assertRaises(ValueError):
            _http_get_bytes("https://evil.example.com/today.json", opener)
        with self.assertRaises(ValueError):
            _http_get_bytes("file:///C:/Windows/win.ini", opener)

    def test_blocks_xml_xxe_doctype(self) -> None:
        malicious = b'<?xml version="1.0"?><!DOCTYPE foo [<!ENTITY xxe "boom">]><Tarih_Date></Tarih_Date>'
        with self.assertRaises(ValueError):
            parse_tcmb_xml(malicious)

    def test_parse_altinkaynak_turkish_numbers_and_quotes(self) -> None:
        self.assertAlmostEqual(parse_altinkaynak_number("51,120"), 51.12)
        self.assertAlmostEqual(parse_altinkaynak_number("6.150"), 6150.0)
        self.assertAlmostEqual(parse_altinkaynak_number("17.232,08"), 17232.08)
        self.assertAlmostEqual(parse_altinkaynak_number("67,51"), 67.51)

        cur = json.dumps([
            {"Kod": "USD", "Alis": "51,120", "Satis": "51,280", "GuncellenmeZamani": "12.12.2026 12:02:24"},
            {"Kod": "EUR", "Alis": "55,020", "Satis": "55,291", "GuncellenmeZamani": "12.12.2026 12:02:24"},
        ]).encode("utf-8")
        gold = json.dumps([
            {"Kod": "HH_T", "Alis": "6.173", "Satis": "6.220", "GuncellenmeZamani": "12.12.2026 12:02:54"},
            {"Kod": "GA", "Alis": "6.150", "Satis": "6.243", "GuncellenmeZamani": "12.12.2026 12:02:54"},
            {"Kod": "C", "Alis": "10.035", "Satis": "10.335", "GuncellenmeZamani": "12.12.2026 12:02:54"},
            {"Kod": "AG_T", "Alis": "67,51", "Satis": "79,44", "GuncellenmeZamani": "12.12.2026 12:02:54"},
            {"Kod": "IAB_KAPANIS", "Alis": "6.160,00", "Satis": "6.160,00", "GuncellenmeZamani": "11.12.2026 00:00:00"},
        ]).encode("utf-8")
        snap = parse_altinkaynak(cur, gold, change_map={"USD": 0.29, "EUR": -0.95, "_SILVER_USD": -0.50})
        self.assertEqual(snap.source, "Altınkaynak")
        self.assertAlmostEqual(snap.quotes["USD"].buying, 51.12)
        self.assertAlmostEqual(snap.quotes["USD"].selling, 51.28)
        self.assertEqual(snap.quotes["EUR"].change, -0.95)
        self.assertAlmostEqual(snap.quotes["GRA"].buying, 6150.0)
        self.assertAlmostEqual(snap.quotes["GRA"].selling, 6243.0)
        self.assertAlmostEqual(snap.quotes["CEYREKALTIN"].selling, 10335.0)
        self.assertAlmostEqual(snap.quotes["GUMUS"].selling, 79.44)
        self.assertAlmostEqual(snap.quotes["GRA"].change, 0.97)  # (6220 - 6160)/6160

    def test_parse_truncgil_api_and_filters_invalid_values(self) -> None:
        sample = json.dumps({
            "Meta_Data": {"Update_Date": "2026-12-12 11:25:02"},
            "Rates": {
                "USD": {"Buying": 51.1934, "Selling": 51.2101, "Change": 0.2},
                "GRA": {"Buying": 6123.95, "Selling": 6125, "Change": 0.95},
                "GUMUS": {"Buying": "71,76", "Selling": "71,84", "Change": "%0,34"},
                "EUR": {"Buying": 0, "Selling": 0, "Change": 0},  # zero -> ignored
                "UNKNOWN": {"Buying": 10, "Selling": 11, "Change": 1},  # unknown -> ignored
            },
        }).encode("utf-8")
        snap = parse_truncgil_api(sample)
        self.assertEqual(snap.updated_at, "2026-12-12 11:25:02")
        self.assertIn("USD", snap.quotes)
        self.assertIn("GRA", snap.quotes)
        self.assertIn("GUMUS", snap.quotes)
        self.assertNotIn("EUR", snap.quotes)
        self.assertNotIn("UNKNOWN", snap.quotes)
        self.assertAlmostEqual(snap.quotes["GUMUS"].selling, 71.84)

    def test_parse_truncgil_v4(self) -> None:
        sample = json.dumps({
            "Update_Date": "2026-12-12 11:25:01",
            "USD": {"Buying": 51.19, "Selling": 51.21, "Change": -0.12},
            "CEYREKALTIN": {"Buying": 10157, "Selling": 10290, "Change": 2.54},
        }).encode("utf-8")
        snap = parse_truncgil_v4(sample)
        self.assertEqual(snap.quotes["CEYREKALTIN"].selling, 10290.0)
        self.assertEqual(snap.quotes["USD"].change, -0.12)

    def test_parse_tcmb_xml(self) -> None:
        xml_bytes = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Tarih_Date Tarih="12.12.2026">'
            '<Currency Kod="USD"><Unit>1</Unit><ForexBuying>51.10</ForexBuying><ForexSelling>51.20</ForexSelling></Currency>'
            '<Currency Kod="EUR"><Unit>1</Unit><ForexBuying>55.10</ForexBuying><ForexSelling>55.30</ForexSelling></Currency>'
            "</Tarih_Date>"
        ).encode("utf-8")
        snap = parse_tcmb_xml(xml_bytes)
        self.assertEqual(snap.source, "TCMB")
        self.assertAlmostEqual(snap.quotes["USD"].buying, 51.10)
        self.assertAlmostEqual(snap.quotes["EUR"].selling, 55.30)

    def test_turkish_formatting(self) -> None:
        self.assertEqual(format_tr_number(51.2101, 4), "51,2101")
        self.assertEqual(format_tr_number(6125.5, 2), "6.125,50")
        self.assertEqual(format_tr_number(10290, 0), "10.290")
        self.assertEqual(format_change(0.95), "+0,95%")
        self.assertEqual(format_change(-0.17), "-0,17%")
        self.assertEqual(format_change(None), "—")


class TestConfigAndThemes(unittest.TestCase):
    def test_hex_validation_and_sanitization(self) -> None:
        self.assertTrue(is_valid_hex_color("#1a2b3c"))
        self.assertFalse(is_valid_hex_color("red"))
        self.assertFalse(is_valid_hex_color("#12345"))
        self.assertFalse(is_valid_hex_color("#GGGGGG"))

        sanitized = sanitize_palette({"bg": "#112233", "text": "javascript:alert(1)"}, DEFAULT_DARK_PALETTE)
        self.assertEqual(sanitized["bg"], "#112233")
        self.assertEqual(sanitized["text"], DEFAULT_DARK_PALETTE["text"])

    def test_config_roundtrip_and_clamping(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cfg_path = Path(tmp) / "config.json"
            cfg = AppConfig(
                theme_mode="light",
                x=-1200,
                y=40,
                width=420,
                height=300,
                alpha=0.88,
                selected_codes=["GRA", "USD", "GUMUS"],
            )
            self.assertTrue(save_config(cfg, cfg_path))
            loaded = load_config(cfg_path)
            self.assertEqual(loaded.theme_mode, "light")
            self.assertEqual(loaded.x, -1200)
            self.assertEqual(loaded.width, 420)
            self.assertEqual(loaded.selected_codes, ["GRA", "USD", "GUMUS"])

            # Tampered / malformed config recovers cleanly
            cfg_path.write_text('{"width": 999999, "alpha": 0.01, "theme_mode": "evil", "selected_codes": ["NOPE"]}', encoding="utf-8")
            recovered = load_config(cfg_path)
            self.assertLessEqual(recovered.width, MAX_WIDTH)
            self.assertGreaterEqual(recovered.alpha, MIN_ALPHA)
            self.assertEqual(recovered.theme_mode, "dark")
            self.assertTrue(len(recovered.selected_codes) >= 1)


class TestMultiMonitorAndWinNative(unittest.TestCase):
    def test_multi_monitor_negative_coordinates_preserved(self) -> None:
        mons = [
            MonitorInfo(0, "PRIMARY", True, 0, 0, 1920, 1080, 0, 0, 1920, 1040),
            MonitorInfo(1, "LEFT", False, -1920, 0, 0, 1080, -1920, 0, 0, 1040),
        ]
        # Valid position on left monitor should stay untouched
        self.assertEqual(ensure_position_visible(-1500, 120, 340, 240, mons), (-1500, 120))
        # Disconnected monitor far off-screen recovers onto primary monitor
        rx, ry = ensure_position_visible(5000, 5000, 340, 240, mons)
        self.assertTrue(0 <= rx < 1920)
        self.assertTrue(0 <= ry < 1040)

    def test_native_monitor_enum_mutex_and_tray_lifecycle(self) -> None:
        mons = get_monitors()
        self.assertGreaterEqual(len(mons), 1)

        g1 = SingleInstanceGuard("Local\\FinanceTracker_TestMutex_Unique_98765")
        self.assertFalse(g1.already_running)
        g2 = SingleInstanceGuard("Local\\FinanceTracker_TestMutex_Unique_98765")
        self.assertTrue(g2.already_running)
        g2.release()
        g1.release()

        ev_q: queue.Queue[tuple[str, object]] = queue.Queue()
        tray = TrayAndHotkeyController(ev_q, lambda: {"visible": True}, initial_hotkey="Kapalı")
        tray.start()
        time.sleep(0.1)
        tray.stop()


class TestWidgetMemoryStability(unittest.TestCase):
    def test_repeated_quote_updates_do_not_leak_widgets_or_memory(self) -> None:
        from finance_tracker.ui_widget import FinanceTrackerApp

        app = FinanceTrackerApp(entry_script=ROOT / "FinanceTracker.pyw")
        try:
            # Stop live background pollers for deterministic offline test
            app._poller.stop()
            app._updater.stop()
            app.root.update_idletasks()
            initial_children = len(app._rows_frame.winfo_children())

            tracemalloc.start()
            base_snap = MarketSnapshot(
                quotes={
                    "USD": RateQuote("USD", 51.19, 51.21, 0.20),
                    "EUR": RateQuote("EUR", 55.24, 55.26, 0.30),
                    "GRA": RateQuote("GRA", 6123.95, 6125.00, 0.95),
                    "CEYREKALTIN": RateQuote("CEYREKALTIN", 10157.0, 10290.0, 2.54),
                    "GUMUS": RateQuote("GUMUS", 71.76, 71.84, 0.34),
                },
                updated_at="2026-12-12 11:30:00",
                source="Test",
                fetched_monotonic=time.monotonic(),
            )

            # Warm up
            for _ in range(20):
                app._snapshot = base_snap
                app._render_quotes()
            gc.collect()
            mem_before, _ = tracemalloc.get_traced_memory()

            # Simulate 500 refreshes (~4+ hours at 30s interval)
            for i in range(500):
                snap = MarketSnapshot(
                    quotes={
                        "USD": RateQuote("USD", 51.19 + (i % 5) * 0.01, 51.21 + (i % 5) * 0.01, 0.20),
                        "EUR": RateQuote("EUR", 55.24, 55.26, -0.15 if i % 2 else 0.30),
                        "GRA": RateQuote("GRA", 6123.95 + i * 0.01, 6125.00 + i * 0.01, 0.95),
                        "CEYREKALTIN": RateQuote("CEYREKALTIN", 10157.0, 10290.0, 2.54),
                        "GUMUS": RateQuote("GUMUS", 71.76, 71.84, 0.34),
                    },
                    updated_at=f"2026-12-12 11:30:{i % 60:02d}",
                    source="Test",
                    fetched_monotonic=time.monotonic(),
                )
                app._snapshot = snap
                app._render_quotes()
            app.root.update_idletasks()
            gc.collect()
            mem_after, _ = tracemalloc.get_traced_memory()
            tracemalloc.stop()

            self.assertEqual(len(app._rows_frame.winfo_children()), initial_children)
            # Net Python heap growth across 500 updates should be negligible (< 16 KB)
            self.assertLess(mem_after - mem_before, 16 * 1024)

            # Verify pin-to-desktop (raptiye) locks movement & keeps topmost strictly False
            was_pin = app._cfg.pin_to_desktop
            app._cfg.pin_to_desktop = False
            app._cfg.lock_position = False
            self.assertFalse(app._is_movement_locked())
            app.toggle_pin_to_desktop()
            self.assertTrue(app._cfg.pin_to_desktop)
            self.assertFalse(app._cfg.always_on_top)
            self.assertFalse(bool(app.root.attributes("-topmost")))
            self.assertTrue(app._is_movement_locked())
            app.toggle_pin_to_desktop()
            self.assertFalse(app._cfg.pin_to_desktop)
            self.assertFalse(app._is_movement_locked())
            app._cfg.pin_to_desktop = was_pin

            # Verify footer never displays "Truncgil"
            self.assertNotIn("truncgil", app._footer_left.cget("text").lower())
            self.assertNotIn("truncgil", app._footer_right.cget("text").lower())

            # Verify logo loaded & change badge width fits cleanly
            self.assertIsNotNone(app._logo_img)
            _, _, badge_w, badge_h = app._col_metrics
            self.assertGreaterEqual(badge_w, 66)
            self.assertGreaterEqual(badge_h, 19)

            # Verify light/dark theme switch + settings dialog open/destroy cleanly
            app.toggle_theme()
            app.toggle_theme()
            app.open_settings()
            app.root.update_idletasks()
            self.assertIsNotNone(app._settings_win)
            app._settings_win.destroy()
            app.root.update_idletasks()
        finally:
            app.shutdown()


if __name__ == "__main__":
    unittest.main(verbosity=2)
