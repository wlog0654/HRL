"""CLI entrypoint for HRL Linux."""

from __future__ import annotations

import argparse
import signal
import sys
from pathlib import Path

from .config_store import SingleInstanceLock, data_dir
from .game_actions import build_diagnostics_report, disconnect_match


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="hrl-linux",
        description="HRL (Hearthstone Reconnect Lite) for Linux",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="Write read-only TCP + log diagnostics to diagnostics.txt without disconnecting.",
    )
    parser.add_argument(
        "--disconnect",
        action="store_true",
        help="Disconnect the active Hearthstone match socket once and exit.",
    )
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="Launch tray and floating button briefly and exit cleanly without disconnecting.",
    )
    args = parser.parse_args(argv)

    if args.inspect:
        report = build_diagnostics_report()
        diag_path = data_dir() / "diagnostics.txt"
        diag_path.parent.mkdir(parents=True, exist_ok=True)
        diag_path.write_text(report, encoding="utf-8")
        sys.stdout.write(report)
        sys.stdout.write(f"Saved to: {diag_path}\n")
        return 0

    if args.disconnect:
        outcome = disconnect_match()
        sys.stdout.write(f"[{outcome.badge}] {outcome.message}\n")
        return 0 if outcome.ok else 1

    lock = SingleInstanceLock(data_dir() / "hrl.lock")
    if not lock.acquire():
        sys.stderr.write("HRL Linux is already running.\n")
        return 0

    try:
        from PyQt5 import QtCore, QtWidgets
        from .ui import HrlController

        QtWidgets.QApplication.setAttribute(QtCore.Qt.AA_EnableHighDpiScaling, True)
        app = QtWidgets.QApplication(sys.argv)
        app.setQuitOnLastWindowClosed(False)

        controller = HrlController(app, smoke=args.smoke)

        # Allow Ctrl+C in terminal to quit cleanly
        signal.signal(signal.SIGINT, lambda *_: controller.quit_app())
        sig_timer = QtCore.QTimer()
        sig_timer.start(250)
        sig_timer.timeout.connect(lambda: None)

        return app.exec_()
    finally:
        lock.release()


if __name__ == "__main__":
    raise SystemExit(main())
