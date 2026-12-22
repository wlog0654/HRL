import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import hrl_linux.turn_reminder as tr
from hrl_linux.turn_reminder import PowerLogTailer, TurnLogParser, TurnReminderMonitor


BG_HEADER = [
    "D 00:00:01.000 GameState.DebugPrintPower() - CREATE_GAME",
    "D 00:00:01.001 GameState.DebugPrintPower() -     GameEntity EntityID=1",
    "D 00:00:01.002 GameState.DebugPrintPower() -     Player EntityID=2 PlayerID=1 GameAccountId=[hi=144115193835963207 lo=12345]",
    "D 00:00:01.003 GameState.DebugPrintPower() -     Player EntityID=3 PlayerID=2 GameAccountId=[hi=0 lo=0]",
    "D 00:00:01.004 GameState.DebugPrintPower() -         tag=BACON_DUMMY_PLAYER value=1",
    "D 00:00:01.005 GameState.DebugPrintGame() - GameType=GT_BATTLEGROUNDS",
    "D 00:00:01.006 GameState.DebugPrintGame() - PlayerID=1, PlayerName=TestPlayer#1234",
]


class TurnReminderTests(unittest.TestCase):
    def test_battlegrounds_turn_fires_only_on_tasklist_main_ready(self):
        parser = TurnLogParser()
        for line in BG_HEADER:
            self.assertFalse(parser.feed(line, live=True))
        self.assertTrue(parser.is_battlegrounds)
        self.assertEqual(parser.local_player_name, "TestPlayer#1234")

        # GameState early packet during combat animation must NOT fire
        self.assertFalse(
            parser.feed(
                "D 00:00:10.000 GameState.DebugPrintPower() - TAG_CHANGE Entity=TestPlayer#1234 tag=CURRENT_PLAYER value=1",
                live=True,
            )
        )
        self.assertFalse(
            parser.feed(
                "D 00:00:10.001 GameState.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY",
                live=True,
            )
        )

        # PowerTaskList actual client animation queue advances -> fires once
        self.assertFalse(
            parser.feed(
                "D 00:00:25.000 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=TestPlayer#1234 tag=CURRENT_PLAYER value=1",
                live=True,
            )
        )
        self.assertTrue(
            parser.feed(
                "D 00:00:25.001 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY",
                live=True,
            )
        )
        # Subsequent MAIN_ACTION in the same turn must NOT double-fire
        self.assertFalse(
            parser.feed(
                "D 00:00:25.002 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_ACTION",
                live=True,
            )
        )

    def test_tailer_silent_replay_and_utf8_newline_alignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Power.log"
            initial = "\n".join(
                BG_HEADER
                + [
                    "D 00:00:25.000 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=TestPlayer#1234 tag=CURRENT_PLAYER value=1",
                    "D 00:00:25.001 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY",
                    "D 00:00:40.000 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_NEXT",
                ]
            ) + "\n"
            p.write_text(initial, encoding="utf-8")

            tailer = PowerLogTailer()
            # Initial attach replays silently without firing historical turns
            self.assertFalse(tailer.poll(p))

            # Partial line without newline should not advance or corrupt UTF-8
            with p.open("ab") as f:
                f.write("D 00:01:00.000 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_".encode("utf-8"))
            self.assertFalse(tailer.poll(p))

            # Finish the line -> now fires!
            with p.open("ab") as f:
                f.write("READY\n".encode("utf-8"))
            self.assertTrue(tailer.poll(p))

    def test_truncation_reported_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "Power.log"
            p.write_text("", encoding="utf-8")
            tailer = PowerLogTailer()
            tailer.poll(p)
            logs = []
            with p.open("a", encoding="utf-8") as f:
                f.write("D 00:10:00 Truncating log, which has reached the size limit of 10000KB\n")
            tailer.poll(p, logs.append)
            tailer.poll(p, logs.append)
            self.assertTrue(tailer.truncation_reported)
            self.assertEqual(len(logs), 1)

    def test_monitor_independent_flash_notify_focus_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            game_dir = Path(tmp)
            session = game_dir / "Logs" / "Hearthstone_2026_12_22_12_00_00"
            session.mkdir(parents=True)
            power_log = session / "Power.log"
            power_log.write_text("\n".join(BG_HEADER) + "\n", encoding="utf-8")

            calls = []
            fired = threading.Event()

            def on_alert(pid, flash, notify, focus):
                calls.append((pid, flash, notify, focus))
                fired.set()

            fake_proc = types.SimpleNamespace(pid=4242, game_dir=game_dir, start_time_utc=None)
            with mock.patch.object(tr, "find_hearthstone_processes", return_value=[fake_proc]), \
                 mock.patch.object(tr, "find_active_log_session_dir", return_value=session):
                mon = TurnReminderMonitor(on_alert, poll_interval_sec=0.02)
                try:
                    self.assertFalse(mon.is_running)
                    mon.configure(False, True, False)
                    self.assertTrue(mon.is_running)
                    time.sleep(0.08)  # silent initial catch-up
                    self.assertEqual(calls, [])

                    with power_log.open("a", encoding="utf-8") as f:
                        f.write(
                            "D 00:00:25.000 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=TestPlayer#1234 tag=CURRENT_PLAYER value=1\n"
                            "D 00:00:25.001 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY\n"
                        )
                    self.assertTrue(fired.wait(1.0))
                    self.assertEqual(calls[-1], (4242, False, True, False))

                    fired.clear()
                    mon.configure(True, True, False)
                    with power_log.open("a", encoding="utf-8") as f:
                        f.write(
                            "D 00:01:00.000 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_NEXT\n"
                            "D 00:01:01.000 PowerTaskList.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY\n"
                        )
                    self.assertTrue(fired.wait(1.0))
                    self.assertEqual(calls[-1], (4242, True, True, False))

                    mon.configure(False, False, False)
                    time.sleep(0.08)
                    self.assertFalse(mon.is_running)
                finally:
                    mon.stop()


if __name__ == "__main__":
    unittest.main()
