using System;
using System.Drawing;
using System.IO;
using HsReconnectLite;

class OverlayTests {
    static int failed;
    static void Check(string name, bool ok) { Console.WriteLine((ok ? "PASS " : "FAIL ") + name); if (!ok) failed++; }
    static int Main() {
        var gesture = new DragGesture(); var threshold = new Size(8, 8);
        gesture.Begin(new Point(110, 110), new Point(100, 100));
        Check("mouse-down alone never completes a click", gesture.Active);
        Check("small hand jitter is a click", gesture.End(new Point(112, 111), threshold));
        gesture.Begin(new Point(110, 110), new Point(100, 100));
        Check("drag updates screen position", gesture.Move(new Point(140, 125), threshold) == new Point(130, 115));
        Check("drag release never triggers click", !gesture.End(new Point(140, 125), threshold));
        gesture.Begin(new Point(110, 110), new Point(100, 100));
        gesture.Move(new Point(150, 110), threshold); gesture.Move(new Point(110, 110), threshold);
        Check("drag away and back never triggers click", !gesture.End(new Point(110, 110), threshold));
        gesture.Begin(Point.Empty, Point.Empty); gesture.Cancel();
        Check("capture lost cancels click", !gesture.End(Point.Empty, threshold));
        gesture.Begin(Point.Empty, Point.Empty);
        Check("large move without intermediate events is drag", !gesture.End(new Point(40, 0), threshold));
        var primary = new Rectangle(0, 0, 1920, 1040); var left = new Rectangle(-1280, 0, 1280, 984);
        Check("disconnected monitor position recovered", OverlayPlacement.Clamp(new Point(3000, 400), new Size(76, 40), new[] { primary }) == new Point(1844, 400));
        Check("negative monitor coordinates retained", OverlayPlacement.Clamp(new Point(-1000, 50), new Size(76, 40), new[] { primary, left }) == new Point(-1000, 50));
        Check("button stays inside bottom edge", OverlayPlacement.Clamp(new Point(40, 1030), new Size(76, 40), new[] { primary }) == new Point(40, 1000));
        Check("missing monitor list handled", OverlayPlacement.Clamp(new Point(20, 20), new Size(76, 40), new Rectangle[0]) == new Point(20, 20));
        var gameRect = new Rectangle(200, 100, 1280, 720);
        var btnSize = new Size(76, 40);
        Point relScreen = RelativeOverlayPlacement.ToScreen(gameRect, btnSize, 0.5, 0.25);
        Check("relative placement maps into game client rect", relScreen == new Point(200 + 602, 100 + 170));
        double outRx, outRy; Point outClamped;
        RelativeOverlayPlacement.FromScreen(new Point(200 + 602, 100 + 170), gameRect, btnSize, out outRx, out outRy, out outClamped);
        Check("relative roundtrip preserves position and clamps inside game", outClamped == relScreen && Math.Abs(outRx - 0.5) < 0.002 && Math.Abs(outRy - 0.25) < 0.002);
        var movedGame = new Rectangle(-1000, 50, 1600, 900);
        Point followed = RelativeOverlayPlacement.ToScreen(movedGame, btnSize, outRx, outRy);
        Check("dragging and resizing game preserves relative anchor", followed.X >= movedGame.Left && followed.X + btnSize.Width <= movedGame.Right && Math.Abs((followed.X - movedGame.Left) - (1600 - 76) * 0.5) <= 2);
        RelativeOverlayPlacement.FromScreen(new Point(9999, -500), gameRect, btnSize, out outRx, out outRy, out outClamped);
        Check("dragging outside game clamps to game edges", outClamped == new Point(gameRect.Right - btnSize.Width, gameRect.Top) && outRx == 1.0 && outRy == 0.0);
        Check("attached visibility hides when game unfocused or absent",
            !RelativeOverlayPlacement.ShouldShow(true, true, false, false) &&
            !RelativeOverlayPlacement.ShouldShow(true, true, true, false) &&
            RelativeOverlayPlacement.ShouldShow(true, true, true, true) &&
            RelativeOverlayPlacement.ShouldShow(true, false, false, false) &&
            !RelativeOverlayPlacement.ShouldShow(false, true, true, true));
        string directory = Path.Combine(Path.GetTempPath(), "HsOverlayTests-" + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(directory);
        string path = Path.Combine(directory, "overlay.ini");
        try {
            var defaults = OverlayPreferences.Load(path);
            Check("missing preferences default to visible, attach on, and alerts off", defaults.Enabled && defaults.AttachToGame && !defaults.FlashOnTurnStart && !defaults.NotifyOnTurnStart && !defaults.FocusOnTurnStart && !defaults.Language.HasValue);
            var preferences = new OverlayPreferences { Enabled = false, AttachToGame = false, Position = new Point(-1000, 70), RelativeX = 0.25, RelativeY = 0.75, FlashOnTurnStart = true, NotifyOnTurnStart = true, FocusOnTurnStart = true, Language = UiLanguage.En };
            Check("preferences saved", preferences.Save(path));
            var loaded = OverlayPreferences.Load(path);
            Check("visibility, attach, coordinates, relative anchor, turn alerts, and language restored", !loaded.Enabled && !loaded.AttachToGame && loaded.Position == new Point(-1000, 70) && Math.Abs(loaded.RelativeX - 0.25) < 0.001 && Math.Abs(loaded.RelativeY - 0.75) < 0.001 && loaded.FlashOnTurnStart && loaded.NotifyOnTurnStart && loaded.FocusOnTurnStart && loaded.Language == UiLanguage.En);
            preferences.Position = new Point(250, 90); preferences.Enabled = true; preferences.AttachToGame = true; preferences.FlashOnTurnStart = false; preferences.NotifyOnTurnStart = true; preferences.Language = UiLanguage.Zh;
            Check("atomic overwrite supported", preferences.Save(path) && OverlayPreferences.Load(path).Position == new Point(250, 90) && OverlayPreferences.Load(path).AttachToGame && !OverlayPreferences.Load(path).FlashOnTurnStart && OverlayPreferences.Load(path).NotifyOnTurnStart && OverlayPreferences.Load(path).FocusOnTurnStart && OverlayPreferences.Load(path).Language == UiLanguage.Zh);
            File.WriteAllText(path, "enabled=nonsense\nattachToGame=bad\nx=2147483647999\ny=oops\nrelX=NaN\nrelY=999\nflashOnTurn=bad\nnotifyOnTurn=xyz\nfocusOnTurn=2\nlang=fr");
            var corrupt = OverlayPreferences.Load(path);
            Check("corrupted settings recover to defaults", corrupt.Enabled && corrupt.AttachToGame && !corrupt.Position.HasValue && Math.Abs(corrupt.RelativeX - RelativeOverlayPlacement.DefaultRelativeX) < 0.001 && !corrupt.FlashOnTurnStart && !corrupt.NotifyOnTurnStart && !corrupt.FocusOnTurnStart && !corrupt.Language.HasValue);
        } finally {
            foreach (string file in Directory.GetFiles(directory)) File.Delete(file);
            Directory.Delete(directory);
        }
        Console.WriteLine("Failures: " + failed); return failed == 0 ? 0 : 1;
    }
}
