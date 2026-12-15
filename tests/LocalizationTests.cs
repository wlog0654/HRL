using System;
using System.IO;
using System.Threading;
using System.Windows.Forms;
using HsReconnectLite;

class LocalizationTests {
    sealed class FakeRuntime : IGameRuntime {
        public bool Running;
        public bool LauncherExists(string path) { return true; }
        public bool IsRunning() { return Running; }
        public void CloseTree() { Running = false; }
        public void Launch(string path) { Running = true; }
        public void Delay(int milliseconds, CancellationToken cancellation) { }
        public bool IsGameWindowReady() { return true; }
        public bool RequestLauncherClose(string path) { return true; }
    }

    static int failed;
    static void Check(string name, bool ok) { Console.WriteLine((ok ? "PASS " : "FAIL ") + name); if (!ok) failed++; }

    static int Main() {
        UiLanguage original = Strings.Current;
        try {
            UiLanguage parsed;
            Check("parses Chinese language tokens", Strings.TryParse("zh", out parsed) && parsed == UiLanguage.Zh && Strings.TryParse("zh-CN", out parsed) && parsed == UiLanguage.Zh && Strings.TryParse("CN", out parsed) && parsed == UiLanguage.Zh);
            Check("parses English language tokens", Strings.TryParse("en", out parsed) && parsed == UiLanguage.En && Strings.TryParse("en-US", out parsed) && parsed == UiLanguage.En);
            Check("rejects unsupported language tokens", !Strings.TryParse("", out parsed) && !Strings.TryParse("ja", out parsed) && !Strings.TryParse(null, out parsed));
            Check("formats canonical config values", Strings.Format(UiLanguage.Zh) == "zh" && Strings.Format(UiLanguage.En) == "en");

            Strings.Current = UiLanguage.Zh;
            Check("Chinese strings and default button label", Strings.T("中文", "English") == "中文" && Strings.DefaultButtonLabel() == "拔线");
            string closeZh = new GameActions(new FakeRuntime()).Execute(false, null, CancellationToken.None);
            Check("Chinese GameActions message localized", closeZh.Contains("炉石") && closeZh.Contains("未运行"));

            Strings.Current = UiLanguage.En;
            Check("English strings and default button label", Strings.T("中文", "English") == "English" && Strings.DefaultButtonLabel() == "Drop");
            string closeEn = new GameActions(new FakeRuntime()).Execute(false, null, CancellationToken.None);
            Check("English GameActions message localized", closeEn.Contains("Hearthstone") && closeEn.Contains("not running"));

            string errorEn, errorZh;
            using (var registration = new HotkeyRegistration(delegate { })) {
                Strings.Current = UiLanguage.En;
                bool okEn = registration.TryChange(HotkeyBinding.FromKeys(Keys.R), null, out errorEn);
                Strings.Current = UiLanguage.Zh;
                bool okZh = registration.TryChange(HotkeyBinding.FromKeys(Keys.R), null, out errorZh);
                Check("HotkeyRegistration invalid-key errors are localized", !okEn && !okZh && errorEn.Contains("Press Ctrl") && errorZh.Contains("请按 Ctrl"));
            }

            string dir = Path.Combine(Path.GetTempPath(), "HrlLocale-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(dir);
            string path = Path.Combine(dir, "overlay.ini");
            try {
                File.WriteAllText(path, "enabled=1\n");
                var legacy = OverlayPreferences.Load(path);
                Check("legacy overlay.ini without lang keeps auto-detect null", !legacy.Language.HasValue);

                legacy.Language = UiLanguage.En;
                Check("saving explicit language persists lang=en", legacy.Save(path) && File.ReadAllText(path).Contains("lang=en") && OverlayPreferences.Load(path).Language == UiLanguage.En);

                legacy.Language = UiLanguage.Zh;
                Check("switching language persists lang=zh", legacy.Save(path) && File.ReadAllText(path).Contains("lang=zh") && OverlayPreferences.Load(path).Language == UiLanguage.Zh);
            } finally {
                if (File.Exists(path)) File.Delete(path);
                if (Directory.Exists(dir)) Directory.Delete(dir);
            }
        } finally {
            Strings.Current = original;
        }
        Console.WriteLine("Failures: " + failed);
        return failed == 0 ? 0 : 1;
    }
}
