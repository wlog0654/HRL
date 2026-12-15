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
                if (processes.Length == 0) throw new InvalidOperationException("炉石未运行。请先打开游戏。");
                if (processes.Length != 1) throw new InvalidOperationException("发现多个炉石进程，无法唯一确定目标。");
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
            text.AppendLine("只读连接诊断 / " + DateTime.Now.ToString("s"));
            text.AppendLine("管理员: " + IsAdmin());
            try {
                uint pid; string ip; int port;
                var rows = Current(out pid, out ip, out port);
                text.AppendLine("日志提示: " + (ip ?? "无") + ":" + port);
                foreach (var row in rows) text.AppendLine(row + " state=" + row.State);
                var selected = ConnectionSelector.Select(rows, pid, ip, port);
                text.AppendLine("候选目标: " + (selected == null ? "无唯一可靠目标，拒绝拔线" : selected.ToString()));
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
        readonly ToolStripMenuItem flashTurnToggle;
        readonly ToolStripMenuItem focusTurnToggle;
        readonly TurnReminderMonitor turnMonitor;
        readonly bool ownsTurnMonitor;
        readonly OverlayPreferences preferences;
        readonly Action disconnectOperation;
        readonly IGameRuntime gameRuntime;
        readonly GameActions gameActions;
        readonly CancellationTokenSource actionStop = new CancellationTokenSource();
        readonly ToolStripItem closeGame, restartGame, closeOverwatch, restartOverwatch;
        readonly ToolStripItem cancelOperation;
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
            ownsTurnMonitor = monitor == null;
            turnMonitor = monitor ?? (smoke ? null : new TurnReminderMonitor(null, null, Program.Log));
            menu = new ContextMenuStrip();
            menu.Items.Add("拔线一次", null, delegate { Reconnect(); });
            menu.Items.Add("设置快捷键…", null, delegate { ConfigureHotkey(); });
            overlayToggle = new ToolStripMenuItem("显示悬浮按钮") { Checked = preferences.Enabled };
            overlayToggle.Click += delegate { SetOverlayVisible(!preferences.Enabled); };
            menu.Items.Add(overlayToggle);
            menu.Items.Add(new ToolStripSeparator());
            flashTurnToggle = new ToolStripMenuItem("到我回合：任务栏闪烁") { Checked = preferences.FlashOnTurnStart };
            flashTurnToggle.Click += delegate { SetTurnReminder(!preferences.FlashOnTurnStart, preferences.FocusOnTurnStart); };
            menu.Items.Add(flashTurnToggle);
            focusTurnToggle = new ToolStripMenuItem("到我回合：强制切回炉石") { Checked = preferences.FocusOnTurnStart };
            focusTurnToggle.Click += delegate { SetTurnReminder(preferences.FlashOnTurnStart, !preferences.FocusOnTurnStart); };
            menu.Items.Add(focusTurnToggle);
            menu.Items.Add(new ToolStripSeparator());
            closeGame = menu.Items.Add("关闭炉石", null, delegate { GameCommand(false); });
            restartGame = menu.Items.Add("重启炉石", null, delegate { GameCommand(true); });
            menu.Items.Add(new ToolStripSeparator());
            closeOverwatch = menu.Items.Add("关闭ow", null, delegate { OverwatchCommand(false); });
            restartOverwatch = menu.Items.Add("重启ow", null, delegate { OverwatchCommand(true); });
            cancelOperation = menu.Items.Add("取消等待", null, delegate {
                if (operationStop != null) { try { operationStop.Cancel(); } catch (ObjectDisposedException) { } }
            });
            cancelOperation.Available = false;
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("保存连接诊断", null, delegate {
                try { Program.Inspect(); }
                catch (Exception ex) { Program.Log("DIAGNOSTICS FAILED " + ex.Message); }
            });
            menu.Items.Add(new ToolStripSeparator());
            menu.Items.Add("退出", null, delegate { ExitThread(); });
            tray = new NotifyIcon();
            RefreshTrayIcon(); tray.Visible = true;
            tray.MouseUp += delegate(object sender, MouseEventArgs e) { if (e.Button == MouseButtons.Right) ShowMenu(Control.MousePosition); };
            overlay = new FloatingButton(Reconnect, SavePreferences, menu, preferences.Position);
            overlay.MenuRequested = ShowMenu; overlay.DisplayChangedCallback = RefreshTrayIcon;
            if (preferences.Enabled) overlay.Show();
            hotkey = new HotkeyRegistration(Reconnect);
            string hotkeyError;
            if (!hotkey.TryChange(preferences.Hotkey, null, out hotkeyError)) {
                Program.Log("HOTKEY UNAVAILABLE " + hotkeyError);
            }
            RefreshHotkeyText();
            if (turnMonitor != null) turnMonitor.Configure(preferences.FlashOnTurnStart, preferences.FocusOnTurnStart);
            Program.Log("START floating=" + preferences.Enabled + " hotkey=" + (hotkey.Current != null) + " flashTurn=" + preferences.FlashOnTurnStart + " focusTurn=" + preferences.FocusOnTurnStart + " admin=" + new WindowsPrincipal(WindowsIdentity.GetCurrent()).IsInRole(WindowsBuiltInRole.Administrator));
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
        void RefreshHotkeyText() {
            string binding = hotkey.Current == null ? "快捷键未启用" : hotkey.Current.ToString();
            menu.Items[0].Text = "拔线一次\t" + binding;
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
            } finally { hotkeyDialog = null; hotkey.Suppressed = false; }
        }
        string ApplyHotkey(HotkeyBinding candidate) {
            string error;
            bool changed = hotkey.TryChange(candidate, delegate {
                var previous = preferences.Hotkey;
                preferences.Hotkey = candidate;
                preferences.Position = overlay.Location;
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
            try { RefreshTrayIcon(); NativeContextMenu.Show(menu, point); }
            catch (Exception ex) { Program.Log("MENU FAILED " + ex.Message); }
        }
        void SetOverlayVisible(bool visible) {
            preferences.Enabled = visible; overlayToggle.Checked = visible;
            if (visible) { overlay.Location = overlay.KeepOnScreen(overlay.Location); overlay.Show(); }
            else overlay.Hide();
            SavePreferences();
        }
        void SetTurnReminder(bool flash, bool focus) {
            preferences.FlashOnTurnStart = flash;
            preferences.FocusOnTurnStart = focus;
            flashTurnToggle.Checked = flash;
            focusTurnToggle.Checked = focus;
            if (turnMonitor != null) turnMonitor.Configure(flash, focus);
            SavePreferences();
            Program.Log("TURN REMINDER flash=" + flash + " focus=" + focus);
        }
        void SavePreferences() {
            if (smoke || overlay == null || overlay.IsDisposed) return;
            preferences.Position = overlay.Location;
            if (!preferences.Save(preferencesPath)) Program.Log("Could not save overlay preferences; current session remains usable.");
        }
        void Reconnect() {
            StartOperation(delegate(CancellationToken token) { token.ThrowIfCancellationRequested(); disconnectOperation(); return "已关闭对局连接，等待游戏自行重连。"; }, "已拔");
        }
        void GameCommand(bool restart) {
            if (!CanOperate()) return;
            string launcher = null;
            if (restart && !TryProgramPath("battle-net-path.txt", "Battle.net.exe", gameRuntime.LauncherExists, out launcher)) return;
            if (!CanOperate()) return;
            StartOperation(delegate(CancellationToken token) { return gameActions.Execute(restart, launcher, token); }, restart ? "已启" : "已关");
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
            var actions = new GameActions(runtime, "守望先锋", 4, 8, 0, Program.Log);
            StartOperation(delegate(CancellationToken token) { return actions.Execute(restart, launcher, token); }, restart ? "已发" : "已关");
        }
        bool TryProgramPath(string configName, string fileName, Func<string, bool> validate, out string path) {
            string config = Path.Combine(Program.DataRoot, configName);
            path = LauncherPreferences.Load(config);
            if (!validate(path)) {
                selectingLauncher = true; hotkey.Suppressed = true;
                try {
                    using (var picker = new OpenFileDialog { Title = "选择 " + fileName, Filter = fileName + "|" + fileName, CheckFileExists = true }) {
                        if (picker.ShowDialog() != DialogResult.OK) return false;
                        path = picker.FileName;
                        if (!validate(path)) { Program.Log("INVALID PROGRAM PATH: " + fileName); overlay.SetFeedback("失败", false, true); return false; }
                        if (!LauncherPreferences.Save(config, path)) { Program.Log("PROGRAM PATH SAVE FAILED; no game action executed."); overlay.SetFeedback("失败", false, true); return false; }
                    }
                } finally { selectingLauncher = false; hotkey.Suppressed = false; }
            }
            return !exiting;
        }
        bool CanOperate() {
            return !exiting && hotkeyDialog == null && !selectingLauncher && !pending && clock.ElapsedMilliseconds - lastAttempt >= 2000;
        }
        void StartOperation(Func<CancellationToken, string> operation, string feedback) {
            if (!CanOperate()) return;
            lastAttempt = clock.ElapsedMilliseconds;
            pending = true; SetOperationMenus(false); overlay.SetFeedback("稍候", true, false);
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
                else { overlay.SetFeedback(failure is OperationCanceledException ? "已停" : "失败", false, !(failure is OperationCanceledException)); }
            } finally { operationStop = null; pending = false; SetOperationMenus(true); }
        }
        static void CloseCurrentConnection() {
            uint pid; string ip; int port;
            var rows = Program.Current(out pid, out ip, out port);
            var target = ConnectionSelector.Select(rows, pid, ip, port);
            Program.Log("TRIGGER logHint=" + (ip ?? "none") + ":" + port + " connections=" + String.Join("; ", rows.Select(r => r.ToString())));
            if (target == null) throw new InvalidOperationException("未找到唯一对局连接。请在对局中使用；可右键保存连接诊断。");
            using (var game = Process.GetProcessById((int)pid))
                if (!String.Equals(game.ProcessName, "Hearthstone", StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("游戏进程已变化，请重试。");
            NativeTcp.Close(target);
            Program.Log("TCP CLOSED " + target);
        }
        protected override void ExitThreadCore() {
            if (exiting) return;
            exiting = true;
            if (logMaintenance != null) logMaintenance.Dispose();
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
