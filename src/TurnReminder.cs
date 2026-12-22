using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace HsReconnectLite {
    public interface ITurnAlerter {
        void AlertTurnStart(bool flash, bool notify, bool focus);
    }

    public sealed class TurnLogParser {
        sealed class PlayerRecord {
            public string EntityId;
            public string PlayerId;
            public bool HasAccount;
            public bool IsDummy;
            public string Name;
        }

        readonly List<PlayerRecord> players = new List<PlayerRecord>();
        PlayerRecord createPlayer;
        bool inGameStateCreate;
        bool inTaskListCreate;
        string taskListCreatePlayerEntityId;
        string taskListCreateStep;
        string gameEntityId;
        string localPlayerEntityId;
        string localPlayerName;
        bool currentPlayerIsLocal;
        bool alertedThisLocalTurn;
        bool gameOver;

        public bool IsBattlegrounds { get; private set; }
        public bool LogTruncated { get; private set; }
        public string LocalPlayerName { get { return localPlayerName; } }

        public bool Feed(string line, bool live) {
            if (String.IsNullOrEmpty(line)) return false;
            if (line.IndexOf("Truncating log, which has reached the size limit", StringComparison.OrdinalIgnoreCase) >= 0) {
                LogTruncated = true;
                return false;
            }
            int gsPower = line.IndexOf("GameState.DebugPrintPower() - ", StringComparison.Ordinal);
            if (gsPower >= 0) {
                ProcessGameStatePower(line.Substring(gsPower + 30).Trim());
                return false;
            }
            int gsGame = line.IndexOf("GameState.DebugPrintGame() - ", StringComparison.Ordinal);
            if (gsGame >= 0) {
                inGameStateCreate = false;
                createPlayer = null;
                ProcessGameStateGame(line.Substring(gsGame + 29).Trim());
                return false;
            }
            int gsChoices = line.IndexOf("GameState.DebugPrintEntityChoices() - ", StringComparison.Ordinal);
            if (gsChoices >= 0) {
                ProcessChoices(line.Substring(gsChoices + 38));
                return false;
            }
            int ptlPower = line.IndexOf("PowerTaskList.DebugPrintPower() - ", StringComparison.Ordinal);
            if (ptlPower >= 0) {
                return ProcessTaskListPower(line.Substring(ptlPower + 34).Trim(), live);
            }
            if (inTaskListCreate && line.IndexOf("PowerTaskList.DebugDump() - Block End=", StringComparison.Ordinal) >= 0) {
                return FinishTaskListCreate(live);
            }
            return false;
        }

        public void Reset() {
            ResetMatch();
            inGameStateCreate = false;
            LogTruncated = false;
        }

        void ResetMatch() {
            players.Clear();
            createPlayer = null;
            inGameStateCreate = true;
            inTaskListCreate = false;
            taskListCreatePlayerEntityId = null;
            taskListCreateStep = null;
            gameEntityId = null;
            localPlayerEntityId = null;
            localPlayerName = null;
            IsBattlegrounds = false;
            currentPlayerIsLocal = false;
            alertedThisLocalTurn = false;
            gameOver = false;
        }

        void ProcessGameStatePower(string body) {
            if (body == "CREATE_GAME") {
                ResetMatch();
                return;
            }
            if (!inGameStateCreate) return;
            if (body.StartsWith("GameEntity EntityID=", StringComparison.Ordinal)) {
                gameEntityId = FirstToken(body.Substring(20));
                createPlayer = null;
                return;
            }
            if (body.StartsWith("Player EntityID=", StringComparison.Ordinal)) {
                createPlayer = ParsePlayerHeader(body);
                if (createPlayer != null) players.Add(createPlayer);
                return;
            }
            if (body.StartsWith("tag=", StringComparison.Ordinal)) {
                if (createPlayer != null && body == "tag=BACON_DUMMY_PLAYER value=1") {
                    createPlayer.IsDummy = true;
                    IsBattlegrounds = true;
                }
                return;
            }
            inGameStateCreate = false;
            createPlayer = null;
            ResolveLocalPlayer();
        }

        void ProcessGameStateGame(string body) {
            if (body.StartsWith("GameType=", StringComparison.Ordinal)) {
                string type = body.Substring(9).Trim();
                if (type.StartsWith("GT_BATTLEGROUNDS", StringComparison.OrdinalIgnoreCase)) IsBattlegrounds = true;
                return;
            }
            if (!body.StartsWith("PlayerID=", StringComparison.Ordinal)) return;
            int comma = body.IndexOf(", PlayerName=", StringComparison.Ordinal);
            if (comma <= 9) return;
            string playerId = body.Substring(9, comma - 9).Trim();
            string name = body.Substring(comma + 13).Trim();
            if (String.IsNullOrEmpty(name) || String.Equals(name, "UNKNOWN HUMAN PLAYER", StringComparison.OrdinalIgnoreCase)) return;
            for (int i = 0; i < players.Count; i++) {
                if (players[i].PlayerId == playerId) {
                    players[i].Name = name;
                    break;
                }
            }
            ResolveLocalPlayer();
        }

        void ProcessChoices(string body) {
            int start = body.IndexOf("Player=", StringComparison.Ordinal);
            if (start < 0) return;
            start += 7;
            int end = body.IndexOf(" TaskList=", start, StringComparison.Ordinal);
            if (end <= start) return;
            string name = body.Substring(start, end - start).Trim();
            if (String.IsNullOrEmpty(name) || String.Equals(name, "UNKNOWN HUMAN PLAYER", StringComparison.OrdinalIgnoreCase)) return;
            if (String.IsNullOrEmpty(localPlayerName)) {
                localPlayerName = name;
                ResolveLocalPlayer();
            }
        }

        bool ProcessTaskListPower(string body, bool live) {
            if (body == "CREATE_GAME") {
                inTaskListCreate = true;
                taskListCreatePlayerEntityId = null;
                taskListCreateStep = null;
                return false;
            }
            if (inTaskListCreate) {
                if (body.StartsWith("GameEntity EntityID=", StringComparison.Ordinal)) {
                    if (String.IsNullOrEmpty(gameEntityId)) gameEntityId = FirstToken(body.Substring(20));
                    taskListCreatePlayerEntityId = null;
                    return false;
                }
                if (body.StartsWith("Player EntityID=", StringComparison.Ordinal)) {
                    var header = ParsePlayerHeader(body);
                    taskListCreatePlayerEntityId = header != null ? header.EntityId : null;
                    return false;
                }
                if (body.StartsWith("tag=", StringComparison.Ordinal)) {
                    if (taskListCreatePlayerEntityId == null && body.StartsWith("tag=STEP value=", StringComparison.Ordinal)) {
                        taskListCreateStep = body.Substring(15).Trim();
                    } else if (taskListCreatePlayerEntityId != null && body == "tag=CURRENT_PLAYER value=1") {
                        if (MatchesLocalPlayer(taskListCreatePlayerEntityId)) currentPlayerIsLocal = true;
                    }
                    return false;
                }
                bool fired = FinishTaskListCreate(live);
                if (fired) return true;
            }
            if (!body.StartsWith("TAG_CHANGE Entity=", StringComparison.Ordinal)) return false;
            int tagIndex = body.IndexOf(" tag=", 18, StringComparison.Ordinal);
            if (tagIndex <= 18) return false;
            int valueIndex = body.IndexOf(" value=", tagIndex + 5, StringComparison.Ordinal);
            if (valueIndex <= tagIndex + 5) return false;
            string entity = body.Substring(18, tagIndex - 18).Trim();
            string tag = body.Substring(tagIndex + 5, valueIndex - (tagIndex + 5)).Trim();
            string value = body.Substring(valueIndex + 7).Trim();

            if (IsGameEntity(entity)) {
                if (tag == "STATE" && value == "COMPLETE") {
                    gameOver = true;
                    currentPlayerIsLocal = false;
                    return false;
                }
                if (tag == "STEP") {
                    if (value == "MAIN_NEXT") {
                        alertedThisLocalTurn = false;
                        return false;
                    }
                    if ((value == "MAIN_READY" || value == "MAIN_ACTION") && currentPlayerIsLocal && !gameOver && !alertedThisLocalTurn) {
                        alertedThisLocalTurn = true;
                        return live;
                    }
                }
                return false;
            }

            if (tag == "PLAYSTATE" && MatchesLocalPlayer(entity)) {
                if (value == "LOST" || value == "WON" || value == "TIED" || value == "CONCEDED") gameOver = true;
                return false;
            }

            if (tag == "CURRENT_PLAYER") {
                if (MatchesLocalPlayer(entity)) {
                    if (value == "1") {
                        currentPlayerIsLocal = true;
                        alertedThisLocalTurn = false;
                    } else if (value == "0") {
                        currentPlayerIsLocal = false;
                        alertedThisLocalTurn = false;
                    }
                } else if (value == "1") {
                    currentPlayerIsLocal = false;
                    alertedThisLocalTurn = false;
                }
            }
            return false;
        }

        bool FinishTaskListCreate(bool live) {
            inTaskListCreate = false;
            taskListCreatePlayerEntityId = null;
            string step = taskListCreateStep;
            taskListCreateStep = null;
            if ((step == "MAIN_READY" || step == "MAIN_ACTION") && currentPlayerIsLocal && !gameOver && !alertedThisLocalTurn) {
                alertedThisLocalTurn = true;
                return live;
            }
            return false;
        }

        void ResolveLocalPlayer() {
            PlayerRecord chosen = null;
            if (!String.IsNullOrEmpty(localPlayerName)) {
                for (int i = 0; i < players.Count; i++) {
                    if (String.Equals(players[i].Name, localPlayerName, StringComparison.Ordinal)) {
                        chosen = players[i];
                        break;
                    }
                }
            }
            if (chosen == null && players.Count >= 2) {
                var nonDummy = players.Where(p => !p.IsDummy).ToList();
                var dummy = players.Where(p => p.IsDummy).ToList();
                if (dummy.Count > 0 && nonDummy.Count == 1) chosen = nonDummy[0];
            }
            if (chosen == null && players.Count >= 2) {
                var withAccount = players.Where(p => p.HasAccount).ToList();
                if (withAccount.Count == 1) chosen = withAccount[0];
            }
            if (chosen != null) {
                localPlayerEntityId = chosen.EntityId;
                if (!String.IsNullOrEmpty(chosen.Name)) localPlayerName = chosen.Name;
            }
        }

        bool IsGameEntity(string entity) {
            return entity == "GameEntity" || (!String.IsNullOrEmpty(gameEntityId) && entity == gameEntityId);
        }

        bool MatchesLocalPlayer(string entity) {
            if (String.IsNullOrEmpty(entity)) return false;
            if (!String.IsNullOrEmpty(localPlayerName) && String.Equals(entity, localPlayerName, StringComparison.Ordinal)) return true;
            if (!String.IsNullOrEmpty(localPlayerEntityId) && String.Equals(entity, localPlayerEntityId, StringComparison.Ordinal)) return true;
            return false;
        }

        static PlayerRecord ParsePlayerHeader(string body) {
            int playerIdIdx = body.IndexOf(" PlayerID=", 16, StringComparison.Ordinal);
            if (playerIdIdx <= 16) return null;
            string entityId = body.Substring(16, playerIdIdx - 16).Trim();
            int accountIdx = body.IndexOf(" GameAccountId=[", playerIdIdx + 10, StringComparison.Ordinal);
            if (accountIdx <= playerIdIdx + 10) return null;
            string playerId = body.Substring(playerIdIdx + 10, accountIdx - (playerIdIdx + 10)).Trim();
            int closeBracket = body.IndexOf(']', accountIdx + 16);
            bool hasAccount = false;
            if (closeBracket > accountIdx + 16) {
                string account = body.Substring(accountIdx + 16, closeBracket - (accountIdx + 16));
                hasAccount = !String.Equals(account.Trim(), "hi=0 lo=0", StringComparison.Ordinal);
            }
            return new PlayerRecord { EntityId = entityId, PlayerId = playerId, HasAccount = hasAccount };
        }

        static string FirstToken(string text) {
            int space = text.IndexOf(' ');
            return (space >= 0 ? text.Substring(0, space) : text).Trim();
        }
    }

    public sealed class PowerLogTailer {
        readonly TurnLogParser parser = new TurnLogParser();
        string currentPath;
        long offset;
        bool initialAttach = true;
        bool truncationReported;

        public bool TruncationReported { get { return truncationReported; } }

        public bool Poll(string path, Action<string> log = null) {
            if (String.IsNullOrEmpty(path) || !File.Exists(path)) {
                if (currentPath != null) {
                    currentPath = null;
                    offset = 0;
                    truncationReported = false;
                    parser.Reset();
                }
                initialAttach = false;
                return false;
            }
            bool switching = !String.Equals(currentPath, path, StringComparison.OrdinalIgnoreCase);
            bool live;
            if (switching) {
                currentPath = path;
                offset = 0;
                truncationReported = false;
                parser.Reset();
                live = !initialAttach;
                initialAttach = false;
            } else {
                live = true;
            }

            bool turnStarted = false;
            using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete)) {
                long length = stream.Length;
                if (length < offset) {
                    offset = 0;
                    truncationReported = false;
                    parser.Reset();
                }
                if (length == offset) return false;
                stream.Seek(offset, SeekOrigin.Begin);
                // Read in bounded chunks and only advance offset past complete newlines so
                // partial writes and multi-byte UTF-8 characters are never split across polls.
                const int chunkSize = 65536;
                var buffer = new byte[chunkSize];
                var pending = new MemoryStream();
                long readPos = offset;
                while (readPos < length) {
                    int toRead = (int)Math.Min(chunkSize, length - readPos);
                    int read = stream.Read(buffer, 0, toRead);
                    if (read <= 0) break;
                    readPos += read;
                    int lastNewline = Array.LastIndexOf(buffer, (byte)'\n', read - 1);
                    if (lastNewline < 0) {
                        if (pending.Length + read > 1024 * 1024) {
                            // Guard against pathological lines without newlines.
                            offset = readPos;
                            pending.SetLength(0);
                            continue;
                        }
                        pending.Write(buffer, 0, read);
                        continue;
                    }
                    int completeBytes = lastNewline + 1;
                    pending.Write(buffer, 0, completeBytes);
                    string text = Encoding.UTF8.GetString(pending.GetBuffer(), 0, (int)pending.Length);
                    pending.SetLength(0);
                    offset = readPos - (read - completeBytes);
                    if (FeedChunk(text, live)) turnStarted = true;
                    int remainder = read - completeBytes;
                    if (remainder > 0) pending.Write(buffer, completeBytes, remainder);
                }
            }
            if (parser.LogTruncated && !truncationReported) {
                truncationReported = true;
                if (log != null) log("TURN MONITOR Power.log hit Hearthstone 10MB limit; set Log.FileSizeLimit.Int=-1 in client.config and restart Hearthstone.");
            }
            return turnStarted;
        }

        bool FeedChunk(string text, bool live) {
            bool triggered = false;
            int start = 0;
            while (start < text.Length) {
                int nl = text.IndexOf('\n', start);
                if (nl < 0) break;
                int len = nl - start;
                if (len > 0 && text[start + len - 1] == '\r') len--;
                if (len > 0 && parser.Feed(text.Substring(start, len), live)) triggered = true;
                start = nl + 1;
            }
            return triggered;
        }
    }

    public sealed class WindowsTurnAlerter : ITurnAlerter {
        [StructLayout(LayoutKind.Sequential)]
        struct FLASHWINFO {
            public uint cbSize;
            public IntPtr hwnd;
            public uint dwFlags;
            public uint uCount;
            public uint dwTimeout;
        }

        [DllImport("user32.dll")] [return: MarshalAs(UnmanagedType.Bool)] static extern bool FlashWindowEx(ref FLASHWINFO pwfi);
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr window);
        [DllImport("user32.dll")] static extern bool BringWindowToTop(IntPtr window);
        [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr window, int command);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr window);
        [DllImport("user32.dll")] static extern bool IsWindow(IntPtr window);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
        [DllImport("user32.dll")] static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool attach);
        [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int processId);
        [DllImport("user32.dll")] static extern void SwitchToThisWindow(IntPtr window, bool altTab);
        [DllImport("kernel32.dll")] static extern uint GetCurrentThreadId();

        readonly Action<string> log;
        readonly Action notifyAction;
        public WindowsTurnAlerter(Action<string> log = null, Action notifyAction = null) {
            this.log = log;
            this.notifyAction = notifyAction;
        }

        public static bool TryFocusHearthstoneWindow() {
            IntPtr hwnd; uint pid;
            if (!TryFindHearthstoneWindow(out hwnd, out pid)) return false;
            return BringToForeground(hwnd, pid);
        }

        public void AlertTurnStart(bool flash, bool notify, bool focus) {
            if (!flash && !notify && !focus) return;
            IntPtr hwnd; uint pid;
            if (!TryFindHearthstoneWindow(out hwnd, out pid)) return;
            if (GetForegroundWindow() == hwnd && !IsIconic(hwnd)) return;

            bool focused = false;
            if (focus) {
                focused = BringToForeground(hwnd, pid);
                if (log != null) log("TURN ALERT focus=" + focused);
            }
            if (notify && !focused && !(GetForegroundWindow() == hwnd && !IsIconic(hwnd))) {
                bool notified = false;
                if (notifyAction != null) {
                    try { notifyAction(); notified = true; }
                    catch (Exception ex) { if (log != null) log("TURN ALERT notify error=" + ex.Message); }
                }
                if (log != null) log("TURN ALERT notify=" + notified);
            }
            if (flash && !focused && !(GetForegroundWindow() == hwnd && !IsIconic(hwnd))) {
                bool flashed = FlashWindow(hwnd);
                if (log != null) log("TURN ALERT flash=" + flashed);
            }
        }

        static bool TryFindHearthstoneWindow(out IntPtr hwnd, out uint pid) {
            hwnd = IntPtr.Zero; pid = 0;
            var games = Process.GetProcessesByName("Hearthstone");
            try {
                if (games.Length != 1) return false;
                IntPtr window = games[0].MainWindowHandle;
                if (window == IntPtr.Zero || !IsWindow(window)) return false;
                uint owner; GetWindowThreadProcessId(window, out owner);
                if (owner != (uint)games[0].Id) return false;
                hwnd = window; pid = owner; return true;
            } catch (Win32Exception) { return false; }
            catch (InvalidOperationException) { return false; }
            finally { foreach (var game in games) game.Dispose(); }
        }

        static bool FlashWindow(IntPtr hwnd) {
            var info = new FLASHWINFO {
                cbSize = (uint)Marshal.SizeOf(typeof(FLASHWINFO)),
                hwnd = hwnd,
                dwFlags = 3u | 12u, // FLASHW_ALL | FLASHW_TIMERNOFG
                uCount = UInt32.MaxValue,
                dwTimeout = 0
            };
            return FlashWindowEx(ref info);
        }

        static bool BringToForeground(IntPtr hwnd, uint pid) {
            if (IsIconic(hwnd)) ShowWindow(hwnd, 9); // SW_RESTORE
            AllowSetForegroundWindow((int)pid);
            AllowSetForegroundWindow(-1); // ASFW_ANY
            if (SetForegroundWindow(hwnd) && GetForegroundWindow() == hwnd) return true;

            IntPtr foreground = GetForegroundWindow();
            uint unused;
            uint foregroundThread = foreground != IntPtr.Zero ? GetWindowThreadProcessId(foreground, out unused) : 0;
            uint targetThread = GetWindowThreadProcessId(hwnd, out unused);
            uint currentThread = GetCurrentThreadId();
            bool attachedForeground = false, attachedTarget = false;
            try {
                if (foregroundThread != 0 && foregroundThread != currentThread)
                    attachedForeground = AttachThreadInput(currentThread, foregroundThread, true);
                if (targetThread != 0 && targetThread != currentThread && targetThread != foregroundThread)
                    attachedTarget = AttachThreadInput(currentThread, targetThread, true);
                BringWindowToTop(hwnd);
                if (IsIconic(hwnd)) ShowWindow(hwnd, 9); else ShowWindow(hwnd, 5);
                SetForegroundWindow(hwnd);
            } finally {
                if (attachedTarget) AttachThreadInput(currentThread, targetThread, false);
                if (attachedForeground) AttachThreadInput(currentThread, foregroundThread, false);
            }
            if (GetForegroundWindow() == hwnd) return true;
            try { SwitchToThisWindow(hwnd, true); } catch { }
            return GetForegroundWindow() == hwnd;
        }
    }

    public sealed class TurnReminderMonitor : IDisposable {
        readonly ITurnAlerter alerter;
        readonly Func<string> powerLogLocator;
        readonly Action<string> log;
        readonly int activePollMs, idlePollMs;
        readonly object gate = new object();
        CancellationTokenSource loopStop;
        Task loopTask;
        volatile bool flashEnabled;
        volatile bool notifyEnabled;
        volatile bool focusEnabled;
        bool disposed;

        public TurnReminderMonitor(ITurnAlerter alerter = null, Func<string> powerLogLocator = null, Action<string> log = null, int activePollMs = 400, int idlePollMs = 1500) {
            this.alerter = alerter ?? new WindowsTurnAlerter(log);
            this.powerLogLocator = powerLogLocator ?? LocateActivePowerLog;
            this.log = log;
            this.activePollMs = Math.Max(20, activePollMs);
            this.idlePollMs = Math.Max(20, idlePollMs);
        }

        public bool IsRunning { get { lock (gate) return loopStop != null && !disposed; } }

        public void Configure(bool flash, bool notify, bool focus) {
            lock (gate) {
                if (disposed) return;
                flashEnabled = flash;
                notifyEnabled = notify;
                focusEnabled = focus;
                bool wantRunning = flash || notify || focus;
                if (wantRunning && loopStop == null) {
                    var stop = new CancellationTokenSource();
                    loopStop = stop;
                    var token = stop.Token;
                    loopTask = Task.Run(delegate { RunLoop(token); });
                } else if (!wantRunning && loopStop != null) {
                    StopLoopLocked();
                }
            }
        }

        void RunLoop(CancellationToken token) {
            var tailer = new PowerLogTailer();
            while (!token.IsCancellationRequested) {
                bool foundGame = false;
                try {
                    string powerLog = powerLogLocator();
                    foundGame = !String.IsNullOrEmpty(powerLog);
                    if (tailer.Poll(powerLog, log) && !token.IsCancellationRequested) {
                        bool flash = flashEnabled, notify = notifyEnabled, focus = focusEnabled;
                        if (flash || notify || focus) alerter.AlertTurnStart(flash, notify, focus);
                    }
                } catch (OperationCanceledException) { break; }
                catch (Exception ex) { if (log != null) log("TURN MONITOR ERROR " + ex.Message); }
                if (token.WaitHandle.WaitOne(foundGame ? activePollMs : idlePollMs)) break;
            }
        }

        void StopLoopLocked() {
            if (loopStop == null) return;
            var stop = loopStop;
            loopStop = null;
            try { stop.Cancel(); } catch (ObjectDisposedException) { }
            var task = loopTask;
            loopTask = null;
            if (task != null) {
                task.ContinueWith(delegate { try { stop.Dispose(); } catch { } });
            } else {
                stop.Dispose();
            }
        }

        public static string LocateActivePowerLog() {
            var games = Process.GetProcessesByName("Hearthstone");
            try {
                if (games.Length != 1) return null;
                var game = games[0];
                string logsRoot = Path.Combine(Path.GetDirectoryName(game.MainModule.FileName), "Logs");
                if (!Directory.Exists(logsRoot)) return null;
                DateTime threshold = game.StartTime.ToUniversalTime().AddSeconds(-10);
                var newest = new DirectoryInfo(logsRoot).GetDirectories()
                    .Where(d => d.CreationTimeUtc >= threshold)
                    .OrderByDescending(d => d.CreationTimeUtc)
                    .FirstOrDefault();
                if (newest == null) return null;
                return Path.Combine(newest.FullName, "Power.log");
            } catch (Win32Exception) { return null; }
            catch (InvalidOperationException) { return null; }
            catch (IOException) { return null; }
            finally { foreach (var game in games) game.Dispose(); }
        }

        public void Dispose() {
            CancellationTokenSource stop;
            Task task;
            lock (gate) {
                if (disposed) return;
                disposed = true;
                stop = loopStop;
                task = loopTask;
                loopStop = null;
                loopTask = null;
            }
            if (stop != null) {
                try { stop.Cancel(); } catch (ObjectDisposedException) { }
                if (task != null) { try { task.Wait(1000); } catch { } }
                stop.Dispose();
            }
        }
    }
}
