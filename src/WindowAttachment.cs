using System;
using System.ComponentModel;
using System.Diagnostics;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace HsReconnectLite {
    public struct GameWindowSnapshot {
        public bool Found;
        public bool Visible;
        public bool GameFocused;
        public bool OwnProcessFocused;
        public Rectangle ClientBounds;

        public bool SameAs(GameWindowSnapshot other) {
            return Found == other.Found
                && Visible == other.Visible
                && GameFocused == other.GameFocused
                && OwnProcessFocused == other.OwnProcessFocused
                && ClientBounds == other.ClientBounds;
        }
    }

    public sealed class WindowsGameWindowTracker : IDisposable {
        const uint EVENT_SYSTEM_FOREGROUND = 0x0003;
        const uint EVENT_SYSTEM_MINIMIZESTART = 0x0016;
        const uint EVENT_SYSTEM_MINIMIZEEND = 0x0017;
        const uint EVENT_OBJECT_DESTROY = 0x8001;
        const uint EVENT_OBJECT_LOCATIONCHANGE = 0x800B;
        const uint WINEVENT_OUTOFCONTEXT = 0x0000;
        const uint WINEVENT_SKIPOWNPROCESS = 0x0002;
        const int OBJID_WINDOW = 0;
        const int CHILDID_SELF = 0;

        delegate void WinEventDelegate(IntPtr hook, uint eventType, IntPtr hwnd, int idObject, int idChild, uint eventThread, uint eventTime);

        [StructLayout(LayoutKind.Sequential)]
        struct RECT { public int Left, Top, Right, Bottom; }
        [StructLayout(LayoutKind.Sequential)]
        struct POINT { public int X, Y; }

        [DllImport("user32.dll")] static extern IntPtr SetWinEventHook(uint eventMin, uint eventMax, IntPtr hmodWinEventProc, WinEventDelegate lpfnWinEventProc, uint idProcess, uint idThread, uint dwFlags);
        [DllImport("user32.dll")] static extern bool UnhookWinEvent(IntPtr hWinEventHook);
        [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] static extern bool IsWindow(IntPtr hwnd);
        [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr hwnd);
        [DllImport("user32.dll")] static extern bool IsIconic(IntPtr hwnd);
        [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
        [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr hwnd, out RECT rect);
        [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr hwnd, ref POINT point);

        readonly Action<GameWindowSnapshot> onChanged;
        readonly uint currentPid = (uint)Process.GetCurrentProcess().Id;
        readonly WinEventDelegate hookCallback;
        readonly Timer discoveryTimer;
        IntPtr foregroundHook = IntPtr.Zero;
        IntPtr minimizeHook = IntPtr.Zero;
        IntPtr locationHook = IntPtr.Zero;
        IntPtr destroyHook = IntPtr.Zero;
        IntPtr trackedHwnd = IntPtr.Zero;
        uint trackedPid;
        GameWindowSnapshot lastSnapshot;
        bool hasSnapshot;
        bool enabled;
        bool disposed;

        public WindowsGameWindowTracker(Action<GameWindowSnapshot> onChanged) {
            this.onChanged = onChanged;
            hookCallback = OnWinEvent;
            discoveryTimer = new Timer { Interval = 1500 };
            discoveryTimer.Tick += delegate { Refresh(true); };
        }

        public GameWindowSnapshot Current { get { return lastSnapshot; } }

        public void SetEnabled(bool active) {
            if (disposed || enabled == active) return;
            enabled = active;
            if (active) {
                InstallHooks();
                discoveryTimer.Start();
                Refresh(true);
            } else {
                discoveryTimer.Stop();
                UninstallHooks();
                trackedHwnd = IntPtr.Zero;
                trackedPid = 0;
                hasSnapshot = false;
                lastSnapshot = new GameWindowSnapshot();
            }
        }

        public void RefreshNow() {
            if (!disposed && enabled) Refresh(true);
        }

        void InstallHooks() {
            uint flags = WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS;
            if (foregroundHook == IntPtr.Zero)
                foregroundHook = SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, IntPtr.Zero, hookCallback, 0, 0, flags);
            if (minimizeHook == IntPtr.Zero)
                minimizeHook = SetWinEventHook(EVENT_SYSTEM_MINIMIZESTART, EVENT_SYSTEM_MINIMIZEEND, IntPtr.Zero, hookCallback, 0, 0, flags);
            if (locationHook == IntPtr.Zero)
                locationHook = SetWinEventHook(EVENT_OBJECT_LOCATIONCHANGE, EVENT_OBJECT_LOCATIONCHANGE, IntPtr.Zero, hookCallback, 0, 0, flags);
            if (destroyHook == IntPtr.Zero)
                destroyHook = SetWinEventHook(EVENT_OBJECT_DESTROY, EVENT_OBJECT_DESTROY, IntPtr.Zero, hookCallback, 0, 0, flags);
        }

        void UninstallHooks() {
            if (foregroundHook != IntPtr.Zero) { UnhookWinEvent(foregroundHook); foregroundHook = IntPtr.Zero; }
            if (minimizeHook != IntPtr.Zero) { UnhookWinEvent(minimizeHook); minimizeHook = IntPtr.Zero; }
            if (locationHook != IntPtr.Zero) { UnhookWinEvent(locationHook); locationHook = IntPtr.Zero; }
            if (destroyHook != IntPtr.Zero) { UnhookWinEvent(destroyHook); destroyHook = IntPtr.Zero; }
        }

        void OnWinEvent(IntPtr hook, uint eventType, IntPtr hwnd, int idObject, int idChild, uint eventThread, uint eventTime) {
            if (disposed || !enabled) return;
            if (eventType == EVENT_OBJECT_LOCATIONCHANGE) {
                if (idObject != OBJID_WINDOW || idChild != CHILDID_SELF || trackedHwnd == IntPtr.Zero || hwnd != trackedHwnd) return;
                Refresh(false);
                return;
            }
            if (eventType == EVENT_OBJECT_DESTROY) {
                if (idObject != OBJID_WINDOW || idChild != CHILDID_SELF || trackedHwnd == IntPtr.Zero || hwnd != trackedHwnd) return;
                trackedHwnd = IntPtr.Zero;
                trackedPid = 0;
                Refresh(false);
                return;
            }
            if (eventType == EVENT_SYSTEM_FOREGROUND) {
                Refresh(trackedHwnd == IntPtr.Zero);
                return;
            }
            if (eventType == EVENT_SYSTEM_MINIMIZESTART || eventType == EVENT_SYSTEM_MINIMIZEEND) {
                if (trackedHwnd == IntPtr.Zero || hwnd == trackedHwnd) Refresh(false);
            }
        }

        void Refresh(bool allowProcessDiscovery) {
            if (trackedHwnd != IntPtr.Zero) {
                if (!IsWindow(trackedHwnd)) {
                    trackedHwnd = IntPtr.Zero;
                    trackedPid = 0;
                } else {
                    uint owner;
                    GetWindowThreadProcessId(trackedHwnd, out owner);
                    if (owner != trackedPid) {
                        trackedHwnd = IntPtr.Zero;
                        trackedPid = 0;
                    }
                }
            }

            if (trackedHwnd == IntPtr.Zero && allowProcessDiscovery) {
                TryFindHearthstoneWindow(out trackedHwnd, out trackedPid);
            }

            var snapshot = BuildSnapshot(trackedHwnd);
            if (!hasSnapshot || !snapshot.SameAs(lastSnapshot)) {
                lastSnapshot = snapshot;
                hasSnapshot = true;
                if (onChanged != null) onChanged(snapshot);
            }
        }

        GameWindowSnapshot BuildSnapshot(IntPtr hwnd) {
            var snap = new GameWindowSnapshot();
            if (hwnd == IntPtr.Zero || !IsWindow(hwnd)) return snap;
            snap.Found = true;
            if (!IsWindowVisible(hwnd) || IsIconic(hwnd)) return snap;

            RECT rc;
            if (!GetClientRect(hwnd, out rc)) return snap;
            int width = rc.Right - rc.Left;
            int height = rc.Bottom - rc.Top;
            if (width < 64 || height < 64) return snap;

            var topLeft = new POINT { X = rc.Left, Y = rc.Top };
            if (!ClientToScreen(hwnd, ref topLeft)) return snap;

            snap.Visible = true;
            snap.ClientBounds = new Rectangle(topLeft.X, topLeft.Y, width, height);

            IntPtr fg = GetForegroundWindow();
            if (fg == hwnd) {
                snap.GameFocused = true;
            } else if (fg != IntPtr.Zero) {
                uint fgPid;
                GetWindowThreadProcessId(fg, out fgPid);
                if (fgPid == trackedPid) snap.GameFocused = true;
                else if (fgPid == currentPid) snap.OwnProcessFocused = true;
            }
            return snap;
        }

        static bool TryFindHearthstoneWindow(out IntPtr hwnd, out uint pid) {
            hwnd = IntPtr.Zero; pid = 0;
            var games = Process.GetProcessesByName("Hearthstone");
            try {
                if (games.Length != 1) return false;
                IntPtr window = games[0].MainWindowHandle;
                if (window == IntPtr.Zero || !IsWindow(window)) return false;
                uint owner;
                GetWindowThreadProcessId(window, out owner);
                if (owner != (uint)games[0].Id) return false;
                hwnd = window;
                pid = owner;
                return true;
            } catch (Win32Exception) { return false; }
            catch (InvalidOperationException) { return false; }
            finally { foreach (var game in games) game.Dispose(); }
        }

        public void Dispose() {
            if (disposed) return;
            disposed = true;
            enabled = false;
            discoveryTimer.Stop();
            discoveryTimer.Dispose();
            UninstallHooks();
        }
    }
}
