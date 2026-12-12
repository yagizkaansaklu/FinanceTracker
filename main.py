"""Entry point for FinanceTracker desktop financial tracking application."""

from __future__ import annotations

from pathlib import Path

from finance_tracker.ui_widget import FinanceTrackerApp
from finance_tracker.win_native import SingleInstanceGuard, enable_dpi_awareness


def main() -> int:
    enable_dpi_awareness()

    guard = SingleInstanceGuard()
    if guard.already_running:
        # Bring existing instance into view rather than stacking duplicate RAM
        guard.notify_existing_instance()
        guard.release()
        return 0

    entry_script = Path(__file__).resolve().with_name("FinanceTracker.pyw")
    if not entry_script.exists():
        entry_script = Path(__file__).resolve()

    try:
        app = FinanceTrackerApp(entry_script=entry_script)
        app.run()
    finally:
        guard.release()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
