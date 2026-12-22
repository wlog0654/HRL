using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Threading;
using HsReconnectLite;

class TurnReminderTests {
    sealed class FakeAlerter : ITurnAlerter {
        public readonly List<string> Calls = new List<string>();
        public readonly ManualResetEvent Signaled = new ManualResetEvent(false);
        public void AlertTurnStart(bool flash, bool notify, bool focus) {
            lock (Calls) Calls.Add("flash=" + flash + ",notify=" + notify + ",focus=" + focus);
            Signaled.Set();
        }
    }

    static int failed;
    static void Check(string name, bool ok) { Console.WriteLine((ok ? "PASS " : "FAIL ") + name); if (!ok) failed++; }

    static string[] BattlegroundsSetup(string gameType, string localName) {
        return new[] {
            "D 17:56:16.3607382 GameState.DebugPrintPower() - CREATE_GAME",
            "D 17:56:16.3607382 GameState.DebugPrintPower() -     GameEntity EntityID=7",
            "D 17:56:16.3607382 GameState.DebugPrintPower() -         tag=CARDTYPE value=GAME",
            "D 17:56:16.3607382 GameState.DebugPrintPower() -     Player EntityID=8 PlayerID=3 GameAccountId=[hi=1000001 lo=2000002]",
            "D 17:56:16.3607382 GameState.DebugPrintPower() -         tag=CARDTYPE value=PLAYER",
            "D 17:56:16.3607382 GameState.DebugPrintPower() -     Player EntityID=9 PlayerID=11 GameAccountId=[hi=0 lo=0]",
            "D 17:56:16.3607382 GameState.DebugPrintPower() -         tag=BACON_DUMMY_PLAYER value=1",
            "D 17:56:16.3607382 GameState.DebugPrintPower() - TAG_CHANGE Entity=7 tag=STATE value=RUNNING ",
            "D 17:56:16.3607382 GameState.DebugPrintGame() - GameType=" + gameType,
            "D 17:56:16.3607382 GameState.DebugPrintGame() - PlayerID=3, PlayerName=" + localName,
            "D 17:56:16.3607382 GameState.DebugPrintGame() - PlayerID=11, PlayerName=光明之锤",
            "D 17:56:17.5104291 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=温蕾萨·风行者 tag=CURRENT_PLAYER value=1 ",
            "D 17:56:17.5104291 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=BEGIN_MULLIGAN "
        };
    }

    static int FeedAll(TurnLogParser parser, IEnumerable<string> lines, bool live) {
        int count = 0;
        foreach (string line in lines) if (parser.Feed(line, live)) count++;
        return count;
    }

    static int Main() {
        // 1. Battlegrounds Solo full lifecycle: hero select, early GameState ignored, Turn 1, Combat 1, Turn 2, Game Over.
        var parser = new TurnLogParser();
        Check("mulligan never fires turn alert", FeedAll(parser, BattlegroundsSetup("GT_BATTLEGROUNDS", "PlayerOne#1234"), true) == 0);
        Check("Battlegrounds detected and local player resolved", parser.IsBattlegrounds && parser.LocalPlayerName == "PlayerOne#1234");

        // Early GameState lines (received before visual animations finish) must NOT trigger alert.
        var earlyServerTurn = new[] {
            "D 17:56:45.3501268 GameState.DebugPrintPower() -     TAG_CHANGE Entity=温蕾萨·风行者 tag=CURRENT_PLAYER value=0 ",
            "D 17:56:45.3501268 GameState.DebugPrintPower() -     TAG_CHANGE Entity=PlayerOne#1234 tag=CURRENT_PLAYER value=1 ",
            "D 17:56:45.3501268 GameState.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY ",
            "D 17:56:45.5956761 GameState.DebugPrintPower() - TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_ACTION "
        };
        Check("early GameState server packets do not fire before animations", FeedAll(parser, earlyServerTurn, true) == 0);

        // PowerTaskList Turn 1: fires once on MAIN_READY, does not double-fire on MAIN_ACTION.
        var taskListTurn1 = new[] {
            "D 17:56:46.3011843 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_NEXT ",
            "D 17:56:46.3011843 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=温蕾萨·风行者 tag=CURRENT_PLAYER value=0 ",
            "D 17:56:46.3011843 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=PlayerOne#1234 tag=CURRENT_PLAYER value=1 ",
            "D 17:56:54.0910600 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY ",
            "D 17:56:55.9335962 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_ACTION "
        };
        Check("PowerTaskList Turn 1 fires exactly once", FeedAll(parser, taskListTurn1, true) == 1);

        // Combat 1: dummy/opponent becomes CURRENT_PLAYER -> must NOT fire even when STEP reaches MAIN_READY / MAIN_ACTION.
        var combat1 = new[] {
            "D 17:57:32.6920037 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_NEXT ",
            "D 17:57:32.6920037 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=PlayerOne#1234 tag=CURRENT_PLAYER value=0 ",
            "D 17:57:32.6920037 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=温蕾萨·风行者 tag=CURRENT_PLAYER value=1 ",
            "D 17:57:32.6920037 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY ",
            "D 17:57:36.7505562 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_ACTION "
        };
        Check("Combat phase never fires turn alert", FeedAll(parser, combat1, true) == 0);

        // Combat ends -> Recruit Turn 2 starts in PowerTaskList -> fires once.
        var turn2 = new[] {
            "D 17:57:43.8575155 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_NEXT ",
            "D 17:57:43.8575155 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=温蕾萨·风行者 tag=CURRENT_PLAYER value=0 ",
            "D 17:57:43.8575155 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=PlayerOne#1234 tag=CURRENT_PLAYER value=1 ",
            "D 17:57:43.8575155 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY ",
            "D 17:57:44.4977908 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_ACTION "
        };
        Check("Recruit Turn 2 after combat fires exactly once", FeedAll(parser, turn2, true) == 1);

        // Match ends -> no further alerts.
        var gameOver = new[] {
            "D 18:05:00.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=PlayerOne#1234 tag=PLAYSTATE value=LOST ",
            "D 18:05:00.1000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STATE value=COMPLETE ",
            "D 18:05:00.2000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_NEXT ",
            "D 18:05:00.2000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY "
        };
        Check("completed match does not fire", FeedAll(parser, gameOver, true) == 0);

        // 2. Second match (Duos) in same session resets gameOver and tracks cleanly.
        Check("Duos match setup resets state", FeedAll(parser, BattlegroundsSetup("GT_BATTLEGROUNDS_DUO", "玩家 甲#999"), true) == 0 && parser.IsBattlegrounds && parser.LocalPlayerName == "玩家 甲#999");
        var duosTurn = new[] {
            "D 18:10:00.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家 甲#999 tag=CURRENT_PLAYER value=1 ",
            "D 18:10:01.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_ACTION "
        };
        Check("Duos Unicode player name with space fires turn alert", FeedAll(parser, duosTurn, true) == 1);

        // 3. Reconnect mid-recruit-turn via PowerTaskList CREATE_GAME snapshot.
        var reconnectLines = new[] {
            "D 18:15:00.0000000 GameState.DebugPrintPower() - CREATE_GAME",
            "D 18:15:00.0000000 GameState.DebugPrintPower() -     GameEntity EntityID=7",
            "D 18:15:00.0000000 GameState.DebugPrintPower() -     Player EntityID=8 PlayerID=3 GameAccountId=[hi=1 lo=2]",
            "D 18:15:00.0000000 GameState.DebugPrintPower() -     Player EntityID=9 PlayerID=11 GameAccountId=[hi=0 lo=0]",
            "D 18:15:00.0000000 GameState.DebugPrintPower() -         tag=BACON_DUMMY_PLAYER value=1",
            "D 18:15:00.0000000 GameState.DebugPrintGame() - GameType=GT_BATTLEGROUNDS",
            "D 18:15:00.0000000 GameState.DebugPrintGame() - PlayerID=3, PlayerName=PlayerOne#1234",
            "D 18:15:00.0000000 PowerTaskList.DebugPrintPower() -     CREATE_GAME",
            "D 18:15:00.0000000 PowerTaskList.DebugPrintPower() -         GameEntity EntityID=7",
            "D 18:15:00.0000000 PowerTaskList.DebugPrintPower() -             tag=STEP value=MAIN_ACTION",
            "D 18:15:00.0000000 PowerTaskList.DebugPrintPower() -         Player EntityID=8 PlayerID=3 GameAccountId=[hi=1 lo=2]",
            "D 18:15:00.0000000 PowerTaskList.DebugPrintPower() -             tag=CURRENT_PLAYER value=1",
            "D 18:15:00.0000000 PowerTaskList.DebugDump() - Block End=(null)"
        };
        var reconnectParser = new TurnLogParser();
        Check("catch-up reconnect snapshot stays silent", FeedAll(reconnectParser, reconnectLines, false) == 0);
        Check("live reconnect into own recruit turn fires once", FeedAll(reconnectParser, reconnectLines, true) == 1);

        // 4. Constructed match (both players have GameAccountId; local identified by DebugPrintEntityChoices).
        var constructed = new TurnLogParser();
        var constructedLines = new[] {
            "D 19:00:00.0000000 GameState.DebugPrintPower() - CREATE_GAME",
            "D 19:00:00.0000000 GameState.DebugPrintPower() -     GameEntity EntityID=1",
            "D 19:00:00.0000000 GameState.DebugPrintPower() -     Player EntityID=2 PlayerID=1 GameAccountId=[hi=11 lo=22]",
            "D 19:00:00.0000000 GameState.DebugPrintPower() -     Player EntityID=3 PlayerID=2 GameAccountId=[hi=33 lo=44]",
            "D 19:00:00.0000000 GameState.DebugPrintGame() - GameType=GT_RANKED",
            "D 19:00:00.0000000 GameState.DebugPrintGame() - PlayerID=1, PlayerName=Alice#1",
            "D 19:00:00.0000000 GameState.DebugPrintGame() - PlayerID=2, PlayerName=Bob#2",
            "D 19:00:00.0000000 GameState.DebugPrintEntityChoices() - id=1 Player=Bob#2 TaskList=7 ChoiceType=MULLIGAN CountMin=0 CountMax=4",
            "D 19:00:05.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=Alice#1 tag=CURRENT_PLAYER value=1 ",
            "D 19:00:05.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY ",
            "D 19:00:10.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=Alice#1 tag=CURRENT_PLAYER value=0 ",
            "D 19:00:10.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=Bob#2 tag=CURRENT_PLAYER value=1 ",
            "D 19:00:10.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY "
        };
        Check("constructed ignores opponent turn and fires on local player turn", FeedAll(constructed, constructedLines, true) == 1);

        // 5. PowerLogTailer: silent catch-up, live append, partial UTF-8 line, truncation notice.
        string dir = Path.Combine(Path.GetTempPath(), "HRL-TurnTests-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(dir);
        string logPath = Path.Combine(dir, "Power.log");
        try {
            var initial = new List<string>(BattlegroundsSetup("GT_BATTLEGROUNDS", "玩家一#1"));
            initial.AddRange(new[] {
                "D 17:56:46.3011843 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=1 ",
                "D 17:56:54.0910600 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY "
            });
            File.WriteAllLines(logPath, initial.ToArray(), new UTF8Encoding(false));

            var tailer = new PowerLogTailer();
            Check("tailer initial attach catches up silently without alerting past turns", !tailer.Poll(logPath));

            // Append combat + partial UTF-8 line for Turn 2 split across two writes.
            string part1 =
                "D 17:57:32.6920037 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=0 \r\n" +
                "D 17:57:32.6920037 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=对手 tag=CURRENT_PLAYER value=1 \r\n" +
                "D 17:57:32.6920037 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY \r\n";
            byte[] nextTurnFull = Encoding.UTF8.GetBytes(
                "D 17:57:43.8575155 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=1 \r\n" +
                "D 17:57:43.8575155 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY \r\n");
            // Split right inside a 3-byte Chinese UTF-8 character in "玩家一#1".
            int splitAt = Encoding.UTF8.GetBytes("D 17:57:43.8575155 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=").Length + 2;
            using (var fs = new FileStream(logPath, FileMode.Append, FileAccess.Write, FileShare.ReadWrite)) {
                byte[] b1 = Encoding.UTF8.GetBytes(part1);
                fs.Write(b1, 0, b1.Length);
                fs.Write(nextTurnFull, 0, splitAt);
            }
            Check("partial UTF-8 line does not trigger prematurely", !tailer.Poll(logPath));

            using (var fs = new FileStream(logPath, FileMode.Append, FileAccess.Write, FileShare.ReadWrite)) {
                fs.Write(nextTurnFull, splitAt, nextTurnFull.Length - splitAt);
            }
            Check("completing split UTF-8 line triggers turn alert cleanly", tailer.Poll(logPath));
            Check("no duplicate alert when file unchanged", !tailer.Poll(logPath));

            // Truncation banner logged once.
            int warnings = 0;
            File.AppendAllText(logPath, "Truncating log, which has reached the size limit of 10000KB\r\n", new UTF8Encoding(false));
            tailer.Poll(logPath, delegate { warnings++; });
            tailer.Poll(logPath, delegate { warnings++; });
            Check("truncation warning logged exactly once", warnings == 1 && tailer.TruncationReported);

            // 6. TurnReminderMonitor lifecycle and independent flash/notify/focus flags.
            var alerter = new FakeAlerter();
            using (var monitor = new TurnReminderMonitor(alerter, delegate { return logPath; }, null, 25, 25)) {
                Check("monitor idle when all switches disabled", !monitor.IsRunning);
                monitor.Configure(true, false, false);
                Check("monitor starts when flash enabled", monitor.IsRunning);
                Thread.Sleep(80); // allow initial silent catch-up
                Check("monitor catch-up fires zero alerts", alerter.Calls.Count == 0);

                // Append a new combat -> recruit turn cycle.
                File.AppendAllText(logPath,
                    "D 17:58:00.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=0 \r\n" +
                    "D 17:58:00.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=对手 tag=CURRENT_PLAYER value=1 \r\n" +
                    "D 17:58:01.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=1 \r\n" +
                    "D 17:58:01.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY \r\n",
                    new UTF8Encoding(false));
                Check("monitor triggers flash-only alert on live turn", alerter.Signaled.WaitOne(1500) && alerter.Calls.Count == 1 && alerter.Calls[0] == "flash=True,notify=False,focus=False");

                alerter.Signaled.Reset();
                monitor.Configure(false, true, false);
                File.AppendAllText(logPath,
                    "D 17:58:30.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=0 \r\n" +
                    "D 17:58:31.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=1 \r\n" +
                    "D 17:58:31.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY \r\n",
                    new UTF8Encoding(false));
                Check("monitor switches live to notify-only alert", alerter.Signaled.WaitOne(1500) && alerter.Calls.Count == 2 && alerter.Calls[1] == "flash=False,notify=True,focus=False");

                alerter.Signaled.Reset();
                monitor.Configure(false, false, true);
                File.AppendAllText(logPath,
                    "D 17:59:00.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=0 \r\n" +
                    "D 17:59:01.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=玩家一#1 tag=CURRENT_PLAYER value=1 \r\n" +
                    "D 17:59:01.0000000 PowerTaskList.DebugPrintPower() -     TAG_CHANGE Entity=GameEntity tag=STEP value=MAIN_READY \r\n",
                    new UTF8Encoding(false));
                Check("monitor switches live to focus-only alert", alerter.Signaled.WaitOne(1500) && alerter.Calls.Count == 3 && alerter.Calls[2] == "flash=False,notify=False,focus=True");

                monitor.Configure(false, false, false);
                Check("monitor stops when all switches disabled", !monitor.IsRunning);
            }
        } finally {
            try { if (Directory.Exists(dir)) Directory.Delete(dir, true); } catch { }
        }

        Console.WriteLine("Failures: " + failed);
        return failed == 0 ? 0 : 1;
    }
}
