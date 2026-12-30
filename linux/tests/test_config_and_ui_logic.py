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
    RelativeOverlayPlacement,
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

    def test_relative_placement_and_attached_visibility(self):
        game = Rect(200, 100, 1480, 820)  # 1280x720
        btn = (76, 40)
        pos = RelativeOverlayPlacement.to_screen(game, btn, 0.5, 0.25)
        self.assertEqual(pos, (200 + 602, 100 + 170))
        rx, ry, clamped = RelativeOverlayPlacement.from_screen(pos, game, btn)
        self.assertEqual(clamped, pos)
        self.assertAlmostEqual(rx, 0.5, places=2)
        self.assertAlmostEqual(ry, 0.25, places=2)

        # Follow moved & resized game window
        moved = Rect(2600, 80, 4200, 980)  # 1600x900 on 2nd monitor
        followed = RelativeOverlayPlacement.to_screen(moved, btn, rx, ry)
        self.assertGreaterEqual(followed[0], moved.left)
        self.assertLessEqual(followed[0] + btn[0], moved.right)
        self.assertAlmostEqual(followed[0] - moved.left, (1600 - 76) * 0.5, delta=2)

        # Drag outside clamps cleanly to game window bounds
        rx2, ry2, clamped2 = RelativeOverlayPlacement.from_screen((9999, -500), game, btn)
        self.assertEqual(clamped2, (game.right - btn[0], game.top))
        self.assertEqual((rx2, ry2), (1.0, 0.0))

        # Visibility matrix
        self.assertFalse(RelativeOverlayPlacement.should_show(True, True, False, False))
        self.assertFalse(RelativeOverlayPlacement.should_show(True, True, True, False))
        self.assertTrue(RelativeOverlayPlacement.should_show(True, True, True, True))
        self.assertTrue(RelativeOverlayPlacement.should_show(True, False, False, False))
        self.assertFalse(RelativeOverlayPlacement.should_show(False, True, True, True))

        # Qt5 X11 HiDPI multi-monitor coordinate mapping (200% DPR on both monitors)
        qt_screens = [
            (Rect(2560, 0, 2560 + 1280, 720), 2.0),  # right monitor (physical 2560..5120 x 0..1440)
            (Rect(0, 0, 1280, 800), 2.0),            # left monitor (physical 0..2560 x 0..1600)
        ]
        hs_phys = Rect(2770, 112, 2770 + 1928, 112 + 1314)
        hs_qt = RelativeOverlayPlacement.physical_rect_to_qt(hs_phys, qt_screens)
        self.assertEqual(hs_qt, Rect(2665, 56, 3629, 713))
        btn_qt = RelativeOverlayPlacement.to_screen(hs_qt, btn, 0.96, 0.50)
        self.assertGreaterEqual(btn_qt[0], hs_qt.left)
        self.assertLessEqual(btn_qt[0] + btn[0], hs_qt.right)

        # Higher-stacked window occlusion check
        self.assertFalse(RelativeOverlayPlacement.is_occluded(btn_qt, btn, []))
        self.assertFalse(
            RelativeOverlayPlacement.is_occluded(btn_qt, btn, [Rect(0, 0, 1280, 800)])
        )
        self.assertTrue(
            RelativeOverlayPlacement.is_occluded(btn_qt, btn, [Rect(2600, 0, 3840, 720)])
        )

    def test_preferences_atomic_roundtrip_and_corruption_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "overlay.ini"
            defaults = OverlayPreferences.load(cfg)
            self.assertTrue(defaults.enabled)
            self.assertTrue(defaults.attach_to_game)
            self.assertFalse(defaults.flash_on_turn)
            self.assertFalse(defaults.notify_on_turn)
            self.assertFalse(defaults.focus_on_turn)

            prefs = OverlayPreferences(
                enabled=False,
                attach_to_game=False,
                position=(120, 340),
                rel_x=0.25,
                rel_y=0.75,
                hotkey=HotkeyBinding("K", MOD_CTRL | MOD_ALT),
                flash_on_turn=True,
                notify_on_turn=True,
                focus_on_turn=True,
                language=UiLanguage.EN,
            )
            self.assertTrue(prefs.save(cfg))
            loaded = OverlayPreferences.load(cfg)
            self.assertFalse(loaded.enabled)
            self.assertFalse(loaded.attach_to_game)
            self.assertEqual(loaded.position, (120, 340))
            self.assertAlmostEqual(loaded.rel_x, 0.25, places=3)
            self.assertAlmostEqual(loaded.rel_y, 0.75, places=3)
            self.assertEqual(loaded.hotkey, HotkeyBinding("K", MOD_CTRL | MOD_ALT))
            self.assertTrue(loaded.flash_on_turn)
            self.assertTrue(loaded.notify_on_turn)
            self.assertTrue(loaded.focus_on_turn)
            self.assertEqual(loaded.language, UiLanguage.EN)

            # Corrupt file falls back cleanly
            cfg.write_text(
                "enabled=bogus\nattachToGame=bad\nrelX=NaN\nrelY=inf\nnotifyOnTurn=xyz\nhotkeyKey=F12\nmodifiers=0\n",
                encoding="utf-8",
            )
            corrupted = OverlayPreferences.load(cfg)
            self.assertTrue(corrupted.enabled)
            self.assertTrue(corrupted.attach_to_game)
            self.assertFalse(corrupted.notify_on_turn)
            self.assertAlmostEqual(corrupted.rel_x, RelativeOverlayPlacement.DEFAULT_REL_X, places=3)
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
