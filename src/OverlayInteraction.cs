using System;
using System.Drawing;
using System.Globalization;
using System.IO;

namespace HsReconnectLite {
    public sealed class DragGesture {
        public bool Active { get; private set; }
        public bool Dragging { get; private set; }
        Point start, origin;
        public void Begin(Point pointer, Point window) { start = pointer; origin = window; Active = true; Dragging = false; }
        public Point Move(Point pointer, Size threshold) {
            if (!Active) return origin;
            int dx = pointer.X - start.X, dy = pointer.Y - start.Y;
            if (Math.Abs((long)dx) >= Math.Max(1, threshold.Width / 2) || Math.Abs((long)dy) >= Math.Max(1, threshold.Height / 2)) Dragging = true;
            return Dragging ? new Point(origin.X + dx, origin.Y + dy) : origin;
        }
        public bool End(Point pointer, Size threshold) {
            if (!Active) return false;
            Move(pointer, threshold);
            bool click = !Dragging; Active = false; return click;
        }
        public void Cancel() { Active = false; }
    }
    public static class OverlayPlacement {
        public static Point Clamp(Point desired, Size size, Rectangle[] areas) {
            if (areas == null || areas.Length == 0) return desired;
            Rectangle best = areas[0]; double nearest = Double.MaxValue;
            foreach (var area in areas) {
                int x = Math.Max(area.Left, Math.Min(desired.X, Math.Max(area.Left, area.Right - size.Width)));
                int y = Math.Max(area.Top, Math.Min(desired.Y, Math.Max(area.Top, area.Bottom - size.Height)));
                double dx = (double)x - desired.X, dy = (double)y - desired.Y;
                double distance = dx * dx + dy * dy;
                if (distance < nearest) { nearest = distance; best = area; }
            }
            return new Point(Math.Max(best.Left, Math.Min(desired.X, Math.Max(best.Left, best.Right - size.Width))),
                Math.Max(best.Top, Math.Min(desired.Y, Math.Max(best.Top, best.Bottom - size.Height))));
        }
    }
    public static class RelativeOverlayPlacement {
        public const double DefaultRelativeX = 0.96;
        public const double DefaultRelativeY = 0.50;

        public static double ClampUnit(double value) {
            if (Double.IsNaN(value) || Double.IsInfinity(value)) return 0.5;
            if (value < 0.0) return 0.0;
            if (value > 1.0) return 1.0;
            return value;
        }

        public static Point ToScreen(Rectangle clientBounds, Size buttonSize, double relX, double relY) {
            int spanX = Math.Max(0, clientBounds.Width - buttonSize.Width);
            int spanY = Math.Max(0, clientBounds.Height - buttonSize.Height);
            int x = clientBounds.Left + (int)Math.Round(ClampUnit(relX) * spanX);
            int y = clientBounds.Top + (int)Math.Round(ClampUnit(relY) * spanY);
            x = Math.Max(clientBounds.Left, Math.Min(x, clientBounds.Left + spanX));
            y = Math.Max(clientBounds.Top, Math.Min(y, clientBounds.Top + spanY));
            return new Point(x, y);
        }

        public static void FromScreen(Point desired, Rectangle clientBounds, Size buttonSize, out double relX, out double relY, out Point clamped) {
            int spanX = Math.Max(0, clientBounds.Width - buttonSize.Width);
            int spanY = Math.Max(0, clientBounds.Height - buttonSize.Height);
            int x = Math.Max(clientBounds.Left, Math.Min(desired.X, clientBounds.Left + spanX));
            int y = Math.Max(clientBounds.Top, Math.Min(desired.Y, clientBounds.Top + spanY));
            clamped = new Point(x, y);
            relX = spanX > 0 ? ClampUnit((double)(x - clientBounds.Left) / spanX) : 0.0;
            relY = spanY > 0 ? ClampUnit((double)(y - clientBounds.Top) / spanY) : 0.0;
        }

        public static bool ShouldShow(bool enabled, bool attachToGame, bool hasGameWindow, bool gameFocusedOrOwnUi) {
            if (!enabled) return false;
            if (!attachToGame) return true;
            return hasGameWindow && gameFocusedOrOwnUi;
        }
    }
    public sealed class OverlayPreferences {
        public bool Enabled = true;
        public bool AttachToGame = true;
        public Point? Position;
        public double RelativeX = RelativeOverlayPlacement.DefaultRelativeX;
        public double RelativeY = RelativeOverlayPlacement.DefaultRelativeY;
        public HotkeyBinding Hotkey = HotkeyBinding.Default;
        public bool FlashOnTurnStart = false;
        public bool NotifyOnTurnStart = false;
        public bool FocusOnTurnStart = false;
        public UiLanguage? Language;
        public static OverlayPreferences Load(string path) {
            var preferences = new OverlayPreferences();
            try {
                if (!File.Exists(path) || new FileInfo(path).Length > 4096) return preferences;
                int x = 0, y = 0, key = 0; uint modifiers = 0;
                bool hasX = false, hasY = false, hasKey = false, hasModifiers = false;
                double relX = RelativeOverlayPlacement.DefaultRelativeX;
                double relY = RelativeOverlayPlacement.DefaultRelativeY;
                bool hasRelX = false, hasRelY = false;
                foreach (string line in File.ReadAllLines(path)) {
                    string[] pair = line.Split(new[] { '=' }, 2); if (pair.Length != 2) continue;
                    if (pair[0] == "enabled" && (pair[1] == "0" || pair[1] == "1")) preferences.Enabled = pair[1] == "1";
                    if (pair[0] == "attachToGame" && (pair[1] == "0" || pair[1] == "1")) preferences.AttachToGame = pair[1] == "1";
                    if (pair[0] == "x") hasX = Int32.TryParse(pair[1], out x);
                    if (pair[0] == "y") hasY = Int32.TryParse(pair[1], out y);
                    if (pair[0] == "relX") hasRelX = Double.TryParse(pair[1], NumberStyles.Float, CultureInfo.InvariantCulture, out relX) && !Double.IsNaN(relX) && !Double.IsInfinity(relX);
                    if (pair[0] == "relY") hasRelY = Double.TryParse(pair[1], NumberStyles.Float, CultureInfo.InvariantCulture, out relY) && !Double.IsNaN(relY) && !Double.IsInfinity(relY);
                    if (pair[0] == "hotkey") hasKey = Int32.TryParse(pair[1], out key);
                    if (pair[0] == "modifiers") hasModifiers = UInt32.TryParse(pair[1], out modifiers);
                    if (pair[0] == "flashOnTurn" && (pair[1] == "0" || pair[1] == "1")) preferences.FlashOnTurnStart = pair[1] == "1";
                    if (pair[0] == "notifyOnTurn" && (pair[1] == "0" || pair[1] == "1")) preferences.NotifyOnTurnStart = pair[1] == "1";
                    if (pair[0] == "focusOnTurn" && (pair[1] == "0" || pair[1] == "1")) preferences.FocusOnTurnStart = pair[1] == "1";
                    if (pair[0] == "lang") {
                        UiLanguage parsed;
                        if (Strings.TryParse(pair[1], out parsed)) preferences.Language = parsed;
                    }
                }
                if (hasX && hasY) preferences.Position = new Point(x, y);
                if (hasRelX && hasRelY) {
                    preferences.RelativeX = RelativeOverlayPlacement.ClampUnit(relX);
                    preferences.RelativeY = RelativeOverlayPlacement.ClampUnit(relY);
                }
                var binding = new HotkeyBinding((System.Windows.Forms.Keys)key, modifiers);
                if (hasKey && hasModifiers && binding.IsValid) preferences.Hotkey = binding;
            } catch { }
            return preferences;
        }
        public bool Save(string path) {
            string temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
            try {
                Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(path)));
                string text = "enabled=" + (Enabled ? "1" : "0") + Environment.NewLine;
                text += "attachToGame=" + (AttachToGame ? "1" : "0") + Environment.NewLine;
                if (Position.HasValue) text += "x=" + Position.Value.X + Environment.NewLine + "y=" + Position.Value.Y + Environment.NewLine;
                text += "relX=" + RelativeOverlayPlacement.ClampUnit(RelativeX).ToString("F4", CultureInfo.InvariantCulture) + Environment.NewLine;
                text += "relY=" + RelativeOverlayPlacement.ClampUnit(RelativeY).ToString("F4", CultureInfo.InvariantCulture) + Environment.NewLine;
                var binding = Hotkey != null && Hotkey.IsValid ? Hotkey : HotkeyBinding.Default;
                text += "hotkey=" + (int)binding.Key + Environment.NewLine + "modifiers=" + binding.Modifiers + Environment.NewLine;
                text += "flashOnTurn=" + (FlashOnTurnStart ? "1" : "0") + Environment.NewLine;
                text += "notifyOnTurn=" + (NotifyOnTurnStart ? "1" : "0") + Environment.NewLine;
                text += "focusOnTurn=" + (FocusOnTurnStart ? "1" : "0") + Environment.NewLine;
                if (Language.HasValue) text += "lang=" + Strings.Format(Language.Value) + Environment.NewLine;
                File.WriteAllText(temporary, text);
                if (File.Exists(path)) File.Replace(temporary, path, null); else File.Move(temporary, path);
                return true;
            } catch { return false; }
            finally { try { if (File.Exists(temporary)) File.Delete(temporary); } catch { } }
        }
    }
}
