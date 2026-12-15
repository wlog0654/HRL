import tempfile
import unittest
from pathlib import Path

from hrl_linux.config_store import (
    DEFAULT_HOTKEY,
    DragGesture,
    HotkeyBinding,
    MOD_ALT,
    MOD_CTRL,
    MOD_SHIFT,
    OverlayPlacement,
    OverlayPreferences,
    Rect,
    RotatingLogger,
    SingleInstanceLock,
)
from hrl_linux.strings import Strings, UiLanguage, format_lang, try_parse


class ConfigAndUiLogicTests(unittest.TestCase):
    def test_localization_parsing_and_switching(self):
        prev = Strings.current
        try:
            self.assertEqual(try_parse("zh_CN"), (True, UiLanguage.ZH))
            self.assertEqual(try_parse("en-US"), (True, UiLanguage.EN))
            self.assertEqual(format_lang(UiLanguage.ZH), "zh")
            self.assertEqual(format_lang(UiLanguage.EN), "en")

            Strings.current = UiLanguage.ZH
            self.assertEqual(Strings.default_button_label(), "拔线")
            Strings.current = UiLanguage.EN
            self.assertEqual(Strings.default_button_label(), "Drop")
        finally:
            Strings.current = prev

    def test_hotkey_validation_rules(self):
        self.assertTrue(DEFAULT_HOTKEY.is_valid)
        self.assertEqual(str(DEFAULT_HOTKEY), "Ctrl+Shift+R")
        self.assertTrue(HotkeyBinding("F9", 0).is_valid)
        self.assertFalse(HotkeyBinding("F12", 0).is_valid)  # F12 reserved
        self.assertFalse(HotkeyBinding("R", 0).is_valid)  # normal key requires modifier
        self.assertTrue(HotkeyBinding("0", MOD_ALT).is_valid)
        self.assertFalse(HotkeyBinding("R", 8).is_valid)  # invalid modifier bits

    def test_drag_gesture_and_placement_clamp(self):
        g = DragGesture()
        g.begin((100, 100), (50, 50))
        self.assertEqual(g.move((102, 101), threshold=4), (50, 50))
        self.assertFalse(g.dragging)
        self.assertTrue(g.end((102, 101), threshold=4))

        g.begin((100, 100), (50, 50))
        self.assertEqual(g.move((110, 105), threshold=4), (60, 55))
        self.assertTrue(g.dragging)
        self.assertFalse(g.end((110, 105), threshold=4))

        monitors = [Rect(0, 0, 1920, 1080), Rect(1920, 0, 3840, 1080)]
        self.assertEqual(OverlayPlacement.clamp((-50, 500), (76, 40), monitors), (0, 500))
        self.assertEqual(OverlayPlacement.clamp((3900, 1200), (76, 40), monitors), (3764, 1040))

    def test_preferences_atomic_roundtrip_and_corruption_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "overlay.ini"
            prefs = OverlayPreferences(
                enabled=False,
                position=(120, 340),
                hotkey=HotkeyBinding("K", MOD_CTRL | MOD_ALT),
                flash_on_turn=True,
                focus_on_turn=True,
                language=UiLanguage.EN,
            )
            self.assertTrue(prefs.save(cfg))
            loaded = OverlayPreferences.load(cfg)
            self.assertFalse(loaded.enabled)
            self.assertEqual(loaded.position, (120, 340))
            self.assertEqual(loaded.hotkey, HotkeyBinding("K", MOD_CTRL | MOD_ALT))
            self.assertTrue(loaded.flash_on_turn)
            self.assertTrue(loaded.focus_on_turn)
            self.assertEqual(loaded.language, UiLanguage.EN)

            # Corrupt file falls back cleanly
            cfg.write_text("enabled=bogus\nhotkeyKey=F12\nmodifiers=0\n", encoding="utf-8")
            corrupted = OverlayPreferences.load(cfg)
            self.assertTrue(corrupted.enabled)
            self.assertEqual(corrupted.hotkey, DEFAULT_HOTKEY)

    def test_single_instance_lock_and_rotating_logger(self):
        with tempfile.TemporaryDirectory() as tmp:
            lock_path = Path(tmp) / "hrl.lock"
            l1 = SingleInstanceLock(lock_path)
            l2 = SingleInstanceLock(lock_path)
            self.assertTrue(l1.acquire())
            self.assertFalse(l2.acquire())
            l1.release()
            self.assertTrue(l2.acquire())
            l2.release()

            log_path = Path(tmp) / "reconnect-lite.log"
            logger = RotatingLogger(log_path, max_bytes=128)
            for i in range(10):
                logger.write(f"entry-{i}-" + ("x" * 30))
            self.assertTrue(log_path.is_file())
            self.assertTrue(log_path.with_name("reconnect-lite.log.old").is_file())


if __name__ == "__main__":
    unittest.main()
