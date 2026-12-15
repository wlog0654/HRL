using System;
using System.Globalization;

namespace HsReconnectLite {
    public enum UiLanguage {
        Zh = 0,
        En = 1
    }

    public static class Strings {
        static volatile int current = (int)SystemDefault();

        public static UiLanguage Current {
            get { return (UiLanguage)current; }
            set { current = (int)value; }
        }

        public static UiLanguage SystemDefault() {
            try {
                string name = CultureInfo.CurrentUICulture.TwoLetterISOLanguageName;
                return String.Equals(name, "zh", StringComparison.OrdinalIgnoreCase) ? UiLanguage.Zh : UiLanguage.En;
            } catch {
                return UiLanguage.En;
            }
        }

        public static bool TryParse(string value, out UiLanguage language) {
            if (!String.IsNullOrWhiteSpace(value)) {
                string normalized = value.Trim().ToLowerInvariant();
                if (normalized == "zh" || normalized == "cn" || normalized.StartsWith("zh-", StringComparison.Ordinal) || normalized.StartsWith("zh_", StringComparison.Ordinal)) {
                    language = UiLanguage.Zh;
                    return true;
                }
                if (normalized == "en" || normalized.StartsWith("en-", StringComparison.Ordinal) || normalized.StartsWith("en_", StringComparison.Ordinal)) {
                    language = UiLanguage.En;
                    return true;
                }
            }
            language = SystemDefault();
            return false;
        }

        public static string Format(UiLanguage language) {
            return language == UiLanguage.Zh ? "zh" : "en";
        }

        public static string T(string zh, string en) {
            return Current == UiLanguage.Zh ? zh : en;
        }

        public static string DefaultButtonLabel() {
            return T("拔线", "Drop");
        }
    }
}
