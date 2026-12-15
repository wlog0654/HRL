import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hrl_linux.connection_selector import (
    Connection,
    ConnectionSelector,
    TCP_ESTABLISHED,
    read_goto_game_serve_hint,
)


class SelectionTests(unittest.TestCase):
    def test_unique_3724_selected_without_log_hint(self):
        rows = [
            Connection(100, "10.0.0.2", 50000, "1.1.1.1", 1119, TCP_ESTABLISHED),
            Connection(100, "10.0.0.2", 50001, "2.2.2.2", 3724, TCP_ESTABLISHED),
            Connection(200, "10.0.0.2", 50002, "3.3.3.3", 3724, TCP_ESTABLISHED),
        ]
        chosen = ConnectionSelector.select(rows, 100, None, 0)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.remote_ip, "2.2.2.2")
        self.assertEqual(chosen.remote_port, 3724)

    def test_multiple_3724_requires_exact_log_hint(self):
        rows = [
            Connection(100, "10.0.0.2", 50001, "2.2.2.2", 3724, TCP_ESTABLISHED),
            Connection(100, "10.0.0.2", 50002, "2.2.2.3", 3724, TCP_ESTABLISHED),
        ]
        self.assertIsNone(ConnectionSelector.select(rows, 100, None, 0))
        chosen = ConnectionSelector.select(rows, 100, "2.2.2.3", 3724)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.remote_ip, "2.2.2.3")

    def test_port_1119_never_guessed_when_hint_missing_or_stale(self):
        rows = [
            Connection(100, "10.0.0.2", 50000, "198.51.100.10", 1119, TCP_ESTABLISHED),
        ]
        self.assertIsNone(ConnectionSelector.select(rows, 100, None, 0))
        self.assertIsNone(ConnectionSelector.select(rows, 100, "198.51.100.11", 1119))
        chosen = ConnectionSelector.select(rows, 100, "198.51.100.10", 1119)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen.remote_port, 1119)

    def test_non_established_ignored(self):
        rows = [
            Connection(100, "10.0.0.2", 50001, "2.2.2.2", 3724, state=8),  # CLOSE_WAIT
        ]
        self.assertIsNone(ConnectionSelector.select(rows, 100, "2.2.2.2", 3724))

    def test_read_goto_game_serve_hint_prefers_latest_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            now = datetime.now().astimezone()
            session = game_dir / "Logs" / now.strftime("Hearthstone_%Y_%m_%d_%H_%M_%S")
            session.mkdir(parents=True)
            log_file = session / "GameNetLogger.log"
            log_file.write_text(
                "D 00:01:00 Network.GotoGameServe() - address=10.1.1.1:3724\n"
                "D 00:02:00 Network.GotoGameServe() - address= 203.0.113.20:1119\n",
                encoding="utf-8",
            )
            ip, port, src = read_goto_game_serve_hint(
                game_dir, now.astimezone(timezone.utc) - timedelta(seconds=2)
            )
            self.assertEqual((ip, port), ("203.0.113.20", 1119))
            self.assertEqual(src, log_file)


if __name__ == "__main__":
    unittest.main()
