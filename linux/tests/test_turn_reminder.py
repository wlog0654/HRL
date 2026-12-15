import tempfile
import unittest
from pathlib import Path

from hrl_linux.turn_reminder import PowerLogTailer, TurnLogParser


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


if __name__ == "__main__":
    unittest.main()
