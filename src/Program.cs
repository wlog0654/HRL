using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows.Forms;

namespace HsReconnectLite {
    static class Program {
        public static readonly string Root = AppDomain.CurrentDomain.BaseDirectory;
        public static readonly string DataRoot = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "HsReconnectLite");
        public static readonly string LogPath = Path.Combine(DataRoot, "reconnect-lite.log");
        static readonly object logGate = new object();
        public static void Log(string message) {
            lock (logGate) {
                try {
                    Directory.CreateDirectory(DataRoot);
                    if (File.Exists(LogPath) && new FileInfo(LogPath).Length > 1024 * 1024) {
                        if (File.Exists(LogPath + ".old")) File.Delete(LogPath + ".old");
                        File.Move(LogPath, LogPath + ".old");
                    }
                    File.AppendAllText(LogPath, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss ") + message + Environment.NewLine, Encoding.UTF8);
                } catch { }
            }
        }
        static bool IsAdmin() {
            using (var id = WindowsIdentity.GetCurrent()) return new WindowsPrincipal(id).IsInRole(WindowsBuiltInRole.Administrator);
        }
        [STAThread]
        static int Main(string[] args) {
            DesktopUi.InitializeDpi();
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            bool inspect = args.Contains("--inspect"), idleProbe = args.Contains("--idle-probe");
            bool smoke = args.Contains("--smoke") || idleProbe;
            if (!inspect && !smoke && !IsAdmin()) {
                try { Process.Start(new ProcessStartInfo(Application.ExecutablePath) { UseShellExecute = true, Verb = "runas", WorkingDirectory = Root }); return 0; }
                catch (Win32Exception) { return 1; }
            }
            try {
                if (inspect) { Inspect(); return 0; }
                bool created;
                using (var mutex = new Mutex(true, smoke ? "Local\\HsReconnectLite-Smoke-" + Process.GetCurrentProcess().Id : "Local\\HsReconnectLite-v1", out created)) {
                    if (!created) { Log("HRL already running; duplicate instance exited."); return 1; }
                    using (var context = new TrayContext(smoke, idleProbe)) Application.Run(context);
                }
                return 0;
            } catch (Exception ex) {
                Log("ERROR " + ex);
                return 1;
            }
        }
        public static List<Connection> Current(out uint pid, out string logIp, out int logPort) {
            pid = 0; logIp = null; logPort = 0;
            var processes = Process.GetProcessesByName("Hearthstone");
            try {
                if (processes.Length == 0) throw new InvalidOperationException(Strings.T("炉石未运行。请先打开游戏。", "Hearthstone is not running. Launch the game first."));
                if (processes.Length != 1) throw new InvalidOperationException(Strings.T("发现多个炉石进程，无法唯一确定目标。", "Multiple Hearthstone processes found; refusing to guess target."));
                var game = processes[0]; pid = (uint)game.Id;
                // Optional hint only. Actual connection enumeration is always fresh.
                try {
                    string logs = Path.Combine(Path.GetDirectoryName(game.MainModule.FileName), "Logs");
                    var newest = new DirectoryInfo(logs).GetDirectories().Where(d => d.CreationTimeUtc >= game.StartTime.ToUniversalTime().AddSeconds(-10))
                        .OrderByDescending(d => d.CreationTimeUtc).FirstOrDefault();
                    if (newest != null) {
                        foreach (string name in new[] { "GameNetLogger.log", "Hearthstone.log" }) {
                            string path = Path.Combine(newest.FullName, name);
                            if (!File.Exists(path)) continue;
                            using (var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete)) {
                                // Read a bounded tail: long sessions must not load huge logs into memory.
                                stream.Seek(Math.Max(0, stream.Length - 262144), SeekOrigin.Begin);
                                using (var reader = new StreamReader(stream)) {
                                    var hits = Regex.Matches(reader.ReadToEnd(), @"Network\.GotoGameServe\(\).*?address=\s*([0-9.]+):(\d+)");
                                    if (hits.Count > 0) {
                                        var last = hits[hits.Count - 1]; logIp = last.Groups[1].Value;
                                        int.TryParse(last.Groups[2].Value, out logPort); break;
                                    }
                                }
                            }
                        }
                    }
                } catch (Exception ex) { Log("Optional log hint unavailable: " + ex.Message); }
                uint targetPid = pid;
                return NativeTcp.Read().Where(r => r.ProcessId == targetPid).ToList();
            } finally { foreach (var process in processes) process.Dispose(); }
        }
        public static void Inspect() {
            var text = new StringBuilder();
            text.AppendLine(Strings.T("只读连接诊断 / ", "Read-only connection diagnostics / ") + DateTime.Now.ToString("s"));
            text.AppendLine(Strings.T("管理员: ", "Administrator: ") + IsAdmin());
            try {
                uint pid; string ip; int port;
                var rows = Current(out pid, out ip, out port);
                text.AppendLine(Strings.T("日志提示: ", "Log hint: ") + (ip ?? Strings.T("无", "none")) + ":" + port);
                foreach (var row in rows) text.AppendLine(row + " state=" + row.State);
                var selected = ConnectionSelector.Select(rows, pid, ip, port);
                text.AppendLine(Strings.T("候选目标: ", "Candidate target: ") + (selected == null ? Strings.T("无唯一可靠目标，拒绝拔线", "No unique reliable target; refusing disconnect") : selected.ToString()));
            } catch (Exception ex) { text.AppendLine(ex.Message); }
            Directory.CreateDirectory(DataRoot);
            string path = Path.Combine(DataRoot, "diagnostics.txt");
            File.WriteAllText(path, text.ToString(), Encoding.UTF8);
            Log("Read-only diagnostics saved: " + path);
        }
    }
    sealed class TrayContext : ApplicationContext {
        readonly NotifyIcon tray;
        readonly HotkeyRegistration hotkey;
        HotkeyDialog hotkeyDialog;
        readonly ContextMenuStrip menu;
        readonly System.Windows.Forms.Timer timer;
        readonly System.Threading.Timer logMaintenance;
        int logMaintenanceRunning;
        readonly FloatingButton overlay;
        readonly ToolStripMenuItem overlayToggle;
        readonly ToolStripMenuItem attachToggle;
        readonly ToolStripMenuItem flashTurnToggle;
        readonly ToolStripMenuItem notifyTurnToggle;
        readonly ToolStripMenuItem focusTurnToggle;
        readonly TurnReminderMonitor turnMonitor;
        readonly WindowsGameWindowTracker windowTracker;
        GameWindowSnapshot lastGameSnapshot;
        bool menuOpen;
        readonly bool ownsTurnMonitor;
        readonly OverlayPreferences preferences;
        readonly Action disconnectOperation;
        readonly IGameRuntime gameRuntime;
        readonly GameActions gameActions;
        readonly CancellationTokenSource actionStop = new CancellationTokenSource();
        readonly ToolStripItem hotkeyMenuItem, closeGame, restartGame, closeOverwatch, restartOverwatch;
        readonly ToolStripItem cancelOperation, diagnosticsMenuItem, languageMenuItem, exitMenuItem;
        CancellationTokenSource operationStop;
        readonly IGameRuntime overwatchRuntimeOverride;
        bool selectingLauncher;
        readonly bool smoke;
        readonly string preferencesPath = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "HsReconnectLite", "overlay.ini");
        readonly Stopwatch clock = Stopwatch.StartNew();
        long lastAttempt = -3000;
        bool pending;
        volatile bool exiting;
        Icon trayIcon;
        int trayIconPixels;
        public TrayContext(bool smoke, bool idleProbe, Action operation = null, IGameRuntime runtime = null, IGameRuntime owRuntime = null, TurnReminderMonitor monitor = null) {
            this.smoke = smoke;
            disconnectOperation = operation ?? CloseCurrentConnection;
            gameRuntime = runtime ?? new WindowsGameRuntime();
            gameActions = new GameActions(gameRuntime);
            overwatchRuntimeOverride = owRuntime;
            preferences = smoke ? new OverlayPreferences() : OverlayPreferences.Load(preferencesPath);
            if (!smoke) Strings.Current = preferences.Language ?? Strings.SystemDefault();
            ownsTurnMonitor = monitor == null;
            turnMonitor = monitor ?? (smoke ? null : new TurnReminderMonitor(new WindowsTurnAlerter(Program.Log, ShowTurnNotification), null, Program.Log));
            menu = new ContextMenuStrip();
            menu.Items.Add("", null, delegate { Reconnect(); });
            hotkeyMenuItem = menu.Items.Add("", null, delegate { ConfigureHotkey(); });
            overlayToggle = new ToolStripMenuItem("") { Checked = preferences.Enabled };
            overlayToggle.Click += delegate { SetOverlayVisible(!preferences.Enabled); };
            menu.Items.Add(overlayToggle);
            attachToggle = new ToolStripMenuItem("") { Checked = preferences.AttachToGame };
            attachToggle.Click += delegate { SetAttachToGame(!preferences.AttachToGame); };
            menu.Items.Add(attachToggle);
            menu.Items.Add(new ToolStripSeparator());
            flashTurnToggle = new ToolStripMenuItem("") { Checked = preferences.FlashOnTurnStart };
            flashTurnToggle.Click += delegate { SetTurnReminder(!preferences.FlashOnTurnStart, preferences.NotifyOnTurnStart, preferences.FocusOnTurnStart); };
            menu.Items.Add(flashTurnToggle);
            notifyTurnToggle = new ToolStripMenuItem("") { Checked = preferences.NotifyOnTurnStart };
            notifyTurnToggle.Click += delegate { SetTurnReminder(preferences.FlashOnTurnStart, !preferences.NotifyOnTurnStart, preferences.FocusOnTurnStart); };
            menu.Items.Add(notifyTurnToggle);
            focusTurnToggle = new ToolStripMenuItem("") { Checked = preferences.FocusOnTurnStart };
            focusTurnToggle.Click += delegate { SetTurnReminder(preferences.FlashOnTurnStart, preferences.NotifyOnTurnStart, !preferences.FocusOnTurnStart); };
            menu.Items.Add(focusTurnToggle);
            menu.Items.Add(new ToolStripSeparator());
            closeGame = menu.Items.Add("", null, delegate { GameCommand(false); });
            restartGame = menu.Items.Add("", null, delegate { GameCommand(true); });
            menu.Items.Add(new ToolStripSeparator());
            closeOverwatch = menu.Items.Add("", null, delegate { OverwatchCommand(false); });
            restartOverwatch = menu.Items.Add("", null, delegate { OverwatchCommand(true); });
            cancelOperation = menu.Items.Add("", null, delegate {
                if (operationStop != null) { try { operationStop.Cancel(); } catch (ObjectDisposedException) { } }
            });
            cancelOperation.Available = false;
            menu.Items.Add(new ToolStripSeparator());
            diagnosticsMenuItem = menu.Items.Add("", null, delegate {
                try { Program.Inspect(); }
                catch (Exception ex) { Program.Log("DIAGNOSTICS FAILED " + ex.Message); }
            });
            languageMenuItem = menu.Items.Add("", null, delegate { ToggleLanguage(); });
            menu.Items.Add(new ToolStripSeparator());
            exitMenuItem = menu.Items.Add("", null, delegate { ExitThread(); });
            tray = new NotifyIcon();
            RefreshTrayIcon(); tray.Visible = true;
            tray.MouseUp += delegate(object sender, MouseEventArgs e) { if (e.Button == MouseButtons.Right) ShowMenu(Control.MousePosition); };
            tray.BalloonTipClicked += delegate { if (!exiting && !smoke) WindowsTurnAlerter.TryFocusHearthstoneWindow(); };
            overlay = new FloatingButton(Reconnect, OnOverlayMoved, menu, preferences.Position);
            overlay.EnsureHandle();
            overlay.MenuRequested = ShowMenu; overlay.DisplayChangedCallback = RefreshTrayIcon;
            overlay.ClampPosition = ClampOverlayPosition;
            windowTracker = smoke ? null : new WindowsGameWindowTracker(OnGameWindowChanged);
            if (windowTracker != null) windowTracker.SetEnabled(preferences.AttachToGame);
            ApplyOverlayPresentation();
            hotkey = new HotkeyRegistration(Reconnect);
            string hotkeyError;
            if (!hotkey.TryChange(preferences.Hotkey, null, out hotkeyError)) {
                Program.Log("HOTKEY UNAVAILABLE " + hotkeyError);
            }
            RefreshLocalizedText();
            if (turnMonitor != null) turnMonitor.Configure(preferences.FlashOnTurnStart, preferences.NotifyOnTurnStart, preferences.FocusOnTurnStart);
            Program.Log("START lang=" + Strings.Format(Strings.Current) + " floating=" + preferences.Enabled + " attach=" + preferences.AttachToGame + " hotkey=" + (hotkey.Current != null) + " flashTurn=" + preferences.FlashOnTurnStart + " notifyTurn=" + preferences.NotifyOnTurnStart + " focusTurn=" + preferences.FocusOnTurnStart + " admin=" + new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator));
            if (smoke) {
                timer = new System.Windows.Forms.Timer { Interval = idleProbe ? 7000 : 1500 };
                timer.Tick += delegate { Program.Log("SMOKE PASS: tray and floating button started; no disconnect invoked."); ExitThread(); };
                timer.Start();
            } else {
                var stop = actionStop.Token;
                logMaintenance = new System.Threading.Timer(delegate { MaintainGameLogs(stop); }, null, 0, 30 * 60 * 1000);
            }
        }
        void MaintainGameLogs(CancellationToken stop) {
            if (stop.IsCancellationRequested || Interlocked.Exchange(ref logMaintenanceRunning, 1) != 0) return;
            try {
                var games = Process.GetProcessesByName("Hearthstone");
                try {
                    // Resolve from the live game's actual path; never guess an installation.
                    if (games.Length != 1) return;
                    var game = games[0];
                    string root = Path.Combine(Path.GetDirectoryName(game.MainModule.FileName), "Logs");
                    var result = LogRetention.Clean(root, game.StartTime.ToUniversalTime(), 256L * 1024 * 1024, 192L * 1024 * 1024, stop);
                    if (result.DeletedFiles > 0 || result.SkippedFiles > 0 || result.RemainingBytes > 256L * 1024 * 1024)
                        Program.Log("LOG CLEANUP before=" + result.BeforeBytes + " remaining=" + result.RemainingBytes + " deleted=" + result.DeletedFiles + " skipped=" + result.SkippedFiles);
                } finally { foreach (var game in games) game.Dispose(); }
            } catch (OperationCanceledException) { }
            catch (Exception ex) { Program.Log("LOG CLEANUP SKIPPED " + ex.Message); }
            finally { Interlocked.Exchange(ref logMaintenanceRunning, 0); }
        }
        void RefreshLocalizedText() {
            hotkeyMenuItem.Text = Strings.T("设置快捷键…", "Set hotkey…");
            overlayToggle.Text = Strings.T("显示悬浮按钮", "Show floating button");
            attachToggle.Text = Strings.T("吸附到炉石窗口", "Attach to Hearthstone window");
            flashTurnToggle.Text = Strings.T("到我回合：任务栏闪烁", "My turn: Flash taskbar");
            notifyTurnToggle.Text = Strings.T("到我回合：系统通知", "My turn: System notification");
            focusTurnToggle.Text = Strings.T("到我回合：强制切回炉石", "My turn: Focus Hearthstone");
            closeGame.Text = Strings.T("关闭炉石", "Close Hearthstone");
            restartGame.Text = Strings.T("重启炉石", "Restart Hearthstone");
            closeOverwatch.Text = Strings.T("关闭ow", "Close OW");
            restartOverwatch.Text = Strings.T("重启ow", "Restart OW");
            cancelOperation.Text = Strings.T("取消等待", "Cancel wait");
            diagnosticsMenuItem.Text = Strings.T("保存连接诊断", "Save diagnostics");
            languageMenuItem.Text = Strings.T("Language / 语言: English", "Language / 语言: 中文");
            exitMenuItem.Text = Strings.T("退出", "Exit");
            RefreshHotkeyText();
            if (overlay != null && !overlay.IsDisposed) overlay.RefreshLanguage();
        }
        void ToggleLanguage() {
            UiLanguage next = Strings.Current == UiLanguage.Zh ? UiLanguage.En : UiLanguage.Zh;
            Strings.Current = next;
            preferences.Language = next;
            RefreshLocalizedText();
            SavePreferences();
            Program.Log("LANGUAGE " + Strings.Format(next));
        }
        void RefreshHotkeyText() {
            string binding = hotkey.Current == null ? Strings.T("快捷键未启用", "Hotkey off") : hotkey.Current.ToString();
            menu.Items[0].Text = Strings.T("拔线一次\t", "Disconnect once\t") + binding;
            tray.Text = "HRL · " + binding;
        }
        void ConfigureHotkey() {
            if (exiting) return;
            if (hotkeyDialog != null) { hotkeyDialog.Activate(); return; }
            hotkey.Suppressed = true;
            try {
                using (var dialog = new HotkeyDialog(preferences.Hotkey, ApplyHotkey)) {
                    hotkeyDialog = dialog; dialog.ShowDialog();
                }
            } finally { hotkeyDialog = null; hotkey.Suppressed = false; if (windowTracker != null) windowTracker.RefreshNow(); ApplyOverlayPresentation(); }
        }
        string ApplyHotkey(HotkeyBinding candidate) {
            string error;
            bool changed = hotkey.TryChange(candidate, delegate {
                var previous = preferences.Hotkey;
                preferences.Hotkey = candidate;
                if (!preferences.AttachToGame || windowTracker == null) preferences.Position = overlay.Location;
                if (smoke || preferences.Save(preferencesPath)) return true;
                preferences.Hotkey = previous; return false;
            }, out error);
            if (changed) RefreshHotkeyText();
            return changed ? null : error;
        }
        void RefreshTrayIcon() {
            if (exiting) return;
            int size = DesktopUi.IconPixels(DesktopUi.TrayDpi);
            if (size == trayIconPixels && trayIcon != null) return;
            Icon replacement = Branding.LoadIcon(size), previous = trayIcon;
            tray.Icon = replacement; trayIcon = replacement; trayIconPixels = size;
            if (previous != null) previous.Dispose();
        }
        void ShowMenu(Point point) {
            if (exiting) return;
            menuOpen = true;
            try { RefreshTrayIcon(); NativeContextMenu.Show(menu, point); }
            catch (Exception ex) { Program.Log("MENU FAILED " + ex.Message); }
            finally { menuOpen = false; if (windowTracker != null) windowTracker.RefreshNow(); ApplyOverlayPresentation(); }
        }
        Point ClampOverlayPosition(Point desired) {
            if (windowTracker != null && preferences.AttachToGame && lastGameSnapshot.Found && lastGameSnapshot.Visible) {
                double rx, ry; Point clamped;
                RelativeOverlayPlacement.FromScreen(desired, lastGameSnapshot.ClientBounds, overlay.Size, out rx, out ry, out clamped);
                return clamped;
            }
            return overlay.KeepOnScreen(desired);
        }
        void OnGameWindowChanged(GameWindowSnapshot snapshot) {
            lastGameSnapshot = snapshot;
            ApplyOverlayPresentation();
        }
        void ApplyOverlayPresentation() {
            if (exiting || overlay == null || overlay.IsDisposed) return;
            if (!preferences.Enabled) {
                if (overlay.Visible) overlay.Hide();
                return;
            }
            if (windowTracker == null || !preferences.AttachToGame) {
                if (!overlay.IsDragging) {
                    Point freePos = preferences.Position.HasValue ? preferences.Position.Value : overlay.Location;
                    overlay.MoveProgrammatically(overlay.KeepOnScreen(freePos));
                }
                if (!overlay.Visible) overlay.Show();
                return;
            }
            bool ownUi = menuOpen || hotkeyDialog != null || selectingLauncher || overlay.IsDragging;
            bool focusAllowed = lastGameSnapshot.GameFocused
                || (overlay.Visible && (lastGameSnapshot.OwnProcessFocused || ownUi));
            bool shouldShow = RelativeOverlayPlacement.ShouldShow(
                preferences.Enabled,
                preferences.AttachToGame,
                lastGameSnapshot.Found && lastGameSnapshot.Visible,
                focusAllowed);
            if (shouldShow) {
                if (!overlay.IsDragging) {
                    Point pos = RelativeOverlayPlacement.ToScreen(lastGameSnapshot.ClientBounds, overlay.Size, preferences.RelativeX, preferences.RelativeY);
                    overlay.MoveProgrammatically(pos);
                }
                if (!overlay.Visible) overlay.Show();
            } else {
                if (overlay.Visible) overlay.Hide();
            }
        }
        void SetOverlayVisible(bool visible) {
            preferences.Enabled = visible; overlayToggle.Checked = visible;
            ApplyOverlayPresentation();
            SavePreferences();
        }
        void SetAttachToGame(bool attach) {
            preferences.AttachToGame = attach;
            attachToggle.Checked = attach;
            if (windowTracker != null) windowTracker.SetEnabled(attach);
            if (!attach) lastGameSnapshot = new GameWindowSnapshot();
            ApplyOverlayPresentation();
            SavePreferences();
            Program.Log("ATTACH TO GAME " + attach);
        }
        void SetTurnReminder(bool flash, bool notify, bool focus) {
            preferences.FlashOnTurnStart = flash;
            preferences.NotifyOnTurnStart = notify;
            preferences.FocusOnTurnStart = focus;
            flashTurnToggle.Checked = flash;
            notifyTurnToggle.Checked = notify;
            focusTurnToggle.Checked = focus;
            if (turnMonitor != null) turnMonitor.Configure(flash, notify, focus);
            SavePreferences();
            Program.Log("TURN REMINDER flash=" + flash + " notify=" + notify + " focus=" + focus);
        }
        void ShowTurnNotification() {
            if (exiting || overlay == null || overlay.IsDisposed) return;
            try {
                overlay.BeginInvoke((Action)delegate {
                    if (exiting || tray == null) return;
                    tray.ShowBalloonTip(
                        5000,
                        Strings.T("HRL · 到你的回合了", "HRL · Your turn"),
                        Strings.T("炉石传说已进入你的回合（点击切回游戏）", "Hearthstone is ready for your turn (click to focus)"),
                        ToolTipIcon.None);
                });
            } catch (InvalidOperationException) { }
        }
        void OnOverlayMoved() {
            if (smoke || overlay == null || overlay.IsDisposed) return;
            if (windowTracker != null && preferences.AttachToGame && lastGameSnapshot.Found && lastGameSnapshot.Visible) {
                double rx, ry; Point clamped;
                RelativeOverlayPlacement.FromScreen(overlay.Location, lastGameSnapshot.ClientBounds, overlay.Size, out rx, out ry, out clamped);
                preferences.RelativeX = rx;
                preferences.RelativeY = ry;
                overlay.MoveProgrammatically(clamped);
            } else {
                preferences.Position = overlay.Location;
            }
            SavePreferences();
        }
        void SavePreferences() {
            if (smoke || overlay == null || overlay.IsDisposed) return;
            if (!preferences.AttachToGame || windowTracker == null) preferences.Position = overlay.Location;
            if (!preferences.Save(preferencesPath)) Program.Log("Could not save overlay preferences; current session remains usable.");
        }
        void Reconnect() {
            StartOperation(delegate(CancellationToken token) { token.ThrowIfCancellationRequested(); disconnectOperation(); return Strings.T("已关闭对局连接，等待游戏自行重连。", "Closed match connection; waiting for Hearthstone to reconnect."); }, Strings.T("已拔", "Done"));
        }
        void GameCommand(bool restart) {
            if (!CanOperate()) return;
            string launcher = null;
            if (restart && !TryProgramPath("battle-net-path.txt", "Battle.net.exe", gameRuntime.LauncherExists, out launcher)) return;
            if (!CanOperate()) return;
            StartOperation(delegate(CancellationToken token) { return gameActions.Execute(restart, launcher, token); }, restart ? Strings.T("已启", "Open") : Strings.T("已关", "Off"));
        }
        void OverwatchCommand(bool restart) {
            if (!CanOperate()) return;
            IGameRuntime runtime = overwatchRuntimeOverride;
            if (runtime == null) {
                string game;
                if (!TryProgramPath("overwatch-path.txt", "Overwatch.exe", delegate(string path) {
                    try { return File.Exists(path) && String.Equals(Path.GetFileName(path), "Overwatch.exe", StringComparison.OrdinalIgnoreCase); }
                    catch (ArgumentException) { return false; }
                }, out game)) return;
                runtime = new OverwatchRuntime(game);
            }
            string launcher = null;
            if (restart && !TryProgramPath("battle-net-path.txt", "Battle.net.exe", runtime.LauncherExists, out launcher)) return;
            if (!CanOperate()) return;
            var actions = new GameActions(runtime, Strings.T("守望先锋", "Overwatch"), 4, 8, 0, Program.Log);
            StartOperation(delegate(CancellationToken token) { return actions.Execute(restart, launcher, token); }, restart ? Strings.T("已发", "Sent") : Strings.T("已关", "Off"));
        }
        bool TryProgramPath(string configName, string fileName, Func<string, bool> validate, out string path) {
            string config = Path.Combine(Program.DataRoot, configName);
            path = LauncherPreferences.Load(config);
            if (!validate(path)) {
                selectingLauncher = true; hotkey.Suppressed = true;
                try {
                    using (var picker = new OpenFileDialog { Title = Strings.T("选择 ", "Select ") + fileName, Filter = fileName + "|" + fileName, CheckFileExists = true }) {
                        if (picker.ShowDialog() != DialogResult.OK) return false;
                        path = picker.FileName;
                        if (!validate(path)) { Program.Log("INVALID PROGRAM PATH: " + fileName); overlay.SetFeedback(Strings.T("失败", "Fail"), false, true); return false; }
                        if (!LauncherPreferences.Save(config, path)) { Program.Log("PROGRAM PATH SAVE FAILED; no game action executed."); overlay.SetFeedback(Strings.T("失败", "Fail"), false, true); return false; }
                    }
                } finally { selectingLauncher = false; hotkey.Suppressed = false; if (windowTracker != null) windowTracker.RefreshNow(); ApplyOverlayPresentation(); }
            }
            return !exiting;
        }
        bool CanOperate() {
            return !exiting && hotkeyDialog == null && !selectingLauncher && !pending && clock.ElapsedMilliseconds - lastAttempt >= 2000;
        }
        void StartOperation(Func<CancellationToken, string> operation, string feedback) {
            if (!CanOperate()) return;
            lastAttempt = clock.ElapsedMilliseconds;
            pending = true; SetOperationMenus(false); overlay.SetFeedback(Strings.T("稍候", "Wait"), true, false);
            var stop = CancellationTokenSource.CreateLinkedTokenSource(actionStop.Token);
            operationStop = stop;
            Task.Run(delegate {
                Exception failure = null;
                string result = null;
                try { result = operation(stop.Token); }
                catch (OperationCanceledException ex) { failure = ex; Program.Log("CANCELLED game operation."); }
                catch (Exception ex) { failure = ex; Program.Log("FAILED " + ex.Message); }
                finally { stop.Dispose(); }
                if (exiting) return;
                try {
                    // Explicit dispatch also works when a native menu or nested message loop
                    // has changed SynchronizationContext.Current.
                    overlay.BeginInvoke((Action)delegate { CompleteOperation(failure, result, feedback); });
                } catch (InvalidOperationException) { /* Window closed while operation finished. */ }
            });
        }
        void SetOperationMenus(bool enabled) { menu.Items[0].Enabled = enabled; closeGame.Enabled = enabled; restartGame.Enabled = enabled; closeOverwatch.Enabled = enabled; restartOverwatch.Enabled = enabled; cancelOperation.Available = !enabled; }
        void CompleteOperation(Exception failure, string result, string feedback) {
            if (exiting) return;
            try {
                if (failure == null) { overlay.SetFeedback(feedback, false, false); Program.Log("DONE " + result); }
                else { overlay.SetFeedback(failure is OperationCanceledException ? Strings.T("已停", "Stop") : Strings.T("失败", "Fail"), false, !(failure is OperationCanceledException)); }
            } finally { operationStop = null; pending = false; SetOperationMenus(true); }
        }
        static void CloseCurrentConnection() {
            uint pid; string ip; int port;
            var rows = Program.Current(out pid, out ip, out port);
            var target = ConnectionSelector.Select(rows, pid, ip, port);
            Program.Log("TRIGGER logHint=" + (ip ?? "none") + ":" + port + " connections=" + String.Join("; ", rows.Select(r => r.ToString())));
            if (target == null) throw new InvalidOperationException(Strings.T("未找到唯一对局连接。请在对局中使用；可右键保存连接诊断。", "No unique match connection found. Trigger during a live match or save diagnostics from the menu."));
            using (var game = Process.GetProcessById((int)pid))
                if (!String.Equals(game.ProcessName, "Hearthstone", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException(Strings.T("游戏进程已变化，请重试。", "Game process changed; try again."));
            NativeTcp.Close(target);
            Program.Log("TCP CLOSED " + target);
        }
        protected override void ExitThreadCore() {
            if (exiting) return;
            exiting = true;
            if (logMaintenance != null) logMaintenance.Dispose();
            if (windowTracker != null) windowTracker.Dispose();
            if (turnMonitor != null && ownsTurnMonitor) turnMonitor.Dispose();
            actionStop.Cancel(); actionStop.Dispose();
            if (timer != null) { timer.Stop(); timer.Dispose(); }
            if (hotkeyDialog != null) hotkeyDialog.Close();
            SavePreferences(); overlay.Dispose();
            if (hotkey != null) hotkey.Dispose();
            tray.Visible = false; tray.Dispose(); menu.Dispose();
            if (trayIcon != null) { trayIcon.Dispose(); trayIcon = null; }
            Program.Log("EXIT"); base.ExitThreadCore();
        }
    }
}
