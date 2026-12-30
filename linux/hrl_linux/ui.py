"""PyQt5 desktop UI: non-activating translucent floating pill button, tray icon, and hotkey dialog."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from PyQt5 import QtCore, QtGui, QtWidgets

try:
    from PyQt5 import QtDBus
    HAS_QT_DBUS = True
except ImportError:
    HAS_QT_DBUS = False

from .config_store import (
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
    data_dir,
)
from .game_actions import (
    ActionOutcome,
    build_diagnostics_report,
    close_hearthstone,
    disconnect_match,
    load_launcher_command,
    restart_hearthstone,
    save_launcher_command,
)
from .log_retention import LogRetention
from .proc_tcp import find_hearthstone_processes
from .strings import Strings, UiLanguage
from .turn_reminder import TurnReminderMonitor
from .x11_desktop import (
    GameWindowSnapshot,
    X11GameWindowTracker,
    X11HotkeyManager,
    X11WindowAlerter,
)

COLOR_BG = QtGui.QColor(24, 32, 36)
COLOR_FG = QtGui.QColor(238, 244, 242)
COLOR_IDLE = QtGui.QColor(151, 224, 203)
COLOR_BUSY = QtGui.QColor(245, 200, 105)
COLOR_OK = QtGui.QColor(115, 225, 145)
COLOR_ERR = QtGui.QColor(242, 118, 112)


def _find_icon_path() -> Optional[Path]:
    repo_root = Path(__file__).resolve().parent.parent.parent
    candidates = [
        repo_root / "assets" / "icon.png",
        Path(__file__).resolve().parent.parent / "assets" / "icon.png",
    ]
    for p in candidates:
        if p.is_file():
            return p
    return None


def _build_app_icon() -> QtGui.QIcon:
    path = _find_icon_path()
    if path is not None:
        return QtGui.QIcon(str(path))
    pix = QtGui.QPixmap(32, 32)
    pix.fill(QtCore.Qt.transparent)
    painter = QtGui.QPainter(pix)
    painter.setRenderHint(QtGui.QPainter.Antialiasing)
    painter.setBrush(COLOR_BG)
    painter.setPen(QtGui.QPen(COLOR_IDLE, 2))
    painter.drawEllipse(3, 3, 26, 26)
    painter.end()
    return QtGui.QIcon(pix)


def _qt_key_to_binding(event: QtGui.QKeyEvent) -> Optional[HotkeyBinding]:
    key = event.key()
    mods = event.modifiers()
    mask = 0
    if mods & QtCore.Qt.ControlModifier:
        mask |= MOD_CTRL
    if mods & QtCore.Qt.AltModifier:
        mask |= MOD_ALT
    if mods & QtCore.Qt.ShiftModifier:
        mask |= MOD_SHIFT

    key_name: Optional[str] = None
    if QtCore.Qt.Key_A <= key <= QtCore.Qt.Key_Z:
        key_name = chr(ord("A") + (key - QtCore.Qt.Key_A))
    elif QtCore.Qt.Key_0 <= key <= QtCore.Qt.Key_9:
        key_name = str(key - QtCore.Qt.Key_0)
    elif QtCore.Qt.Key_F1 <= key <= QtCore.Qt.Key_F24:
        fn_num = 1 + (key - QtCore.Qt.Key_F1)
        key_name = f"F{fn_num}"

    if key_name is None:
        return None
    binding = HotkeyBinding(key=key_name, modifiers=mask)
    return binding if binding.is_valid else None


class FloatingButton(QtWidgets.QWidget):
    """Topmost translucent non-activating pill button mirroring src/FloatingButton.cs."""

    def __init__(
        self,
        on_activate: Callable[[], None],
        on_moved: Callable[[Tuple[int, int]], None],
        menu: QtWidgets.QMenu,
        saved_position: Optional[Tuple[int, int]] = None,
    ) -> None:
        super().__init__(
            None,
            QtCore.Qt.FramelessWindowHint
            | QtCore.Qt.WindowStaysOnTopHint
            | QtCore.Qt.Tool
            | QtCore.Qt.WindowDoesNotAcceptFocus,
        )
        self.setAttribute(QtCore.Qt.WA_TranslucentBackground, True)
        self.setAttribute(QtCore.Qt.WA_ShowWithoutActivating, True)
        self.setFocusPolicy(QtCore.Qt.NoFocus)
        self.setWindowTitle("HRL Floating Button")
        self.setFixedSize(76, 40)

        self._on_activate = on_activate
        self._on_moved = on_moved
        self._menu = menu
        self._gesture = DragGesture()
        self.clamp_position: Optional[Callable[[Tuple[int, int]], Tuple[int, int]]] = None
        self._label = Strings.default_button_label()
        self._accent = COLOR_IDLE
        self._busy = False
        self._opacity = 0.68

        icon_path = _find_icon_path()
        self._badge = (
            QtGui.QPixmap(str(icon_path)).scaled(
                18, 18, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation
            )
            if icon_path is not None
            else None
        )

        self._feedback_timer = QtCore.QTimer(self)
        self._feedback_timer.setSingleShot(True)
        self._feedback_timer.setInterval(2200)
        self._feedback_timer.timeout.connect(self._reset_idle)

        initial = saved_position
        if initial is None:
            screen = QtGui.QGuiApplication.primaryScreen()
            if screen is not None:
                g = screen.availableGeometry()
                initial = (g.right() - self.width() - 24, g.top() + g.height() // 2)
            else:
                initial = (100, 100)
        clamped = self._clamp(initial)
        self.move(clamped[0], clamped[1])

    def _screen_rects(self) -> List[Rect]:
        rects: List[Rect] = []
        for scr in QtGui.QGuiApplication.screens():
            g = scr.availableGeometry()
            rects.append(Rect(g.left(), g.top(), g.right() + 1, g.bottom() + 1))
        return rects

    @property
    def is_dragging(self) -> bool:
        return self._gesture.active and self._gesture.dragging

    def move_programmatically(self, pos: Tuple[int, int]) -> None:
        if self.x() != pos[0] or self.y() != pos[1]:
            self.move(pos[0], pos[1])

    def _clamp(self, pos: Tuple[int, int]) -> Tuple[int, int]:
        if self.clamp_position is not None:
            return self.clamp_position(pos)
        return OverlayPlacement.clamp(pos, (self.width(), self.height()), self._screen_rects())

    def _reset_idle(self) -> None:
        self._busy = False
        self._label = Strings.default_button_label()
        self._accent = COLOR_IDLE
        self.update()

    def set_busy(self, label: Optional[str] = None) -> None:
        self._feedback_timer.stop()
        self._busy = True
        self._label = label or Strings.t("处理中", "Wait")
        self._accent = COLOR_BUSY
        self.update()

    def show_feedback(self, label: str, ok: bool) -> None:
        self._busy = False
        self._label = label
        self._accent = COLOR_OK if ok else COLOR_ERR
        self.update()
        self._feedback_timer.start()

    def refresh_language(self) -> None:
        if not self._busy and not self._feedback_timer.isActive():
            self._label = Strings.default_button_label()
            self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.Antialiasing, True)
        painter.setRenderHint(QtGui.QPainter.TextAntialiasing, True)
        painter.setOpacity(self._opacity)

        w, h = self.width(), self.height()
        radius = (h - 2) / 2.0
        path = QtGui.QPainterPath()
        path.addRoundedRect(1.0, 1.0, w - 2.0, h - 2.0, radius, radius)
        painter.fillPath(path, COLOR_BG)

        # Subtle crisp outline
        painter.setPen(QtGui.QPen(QtGui.QColor(255, 255, 255, 36), 1.0))
        painter.drawPath(path)

        left = 7
        if self._badge is not None:
            painter.drawPixmap(left, (h - self._badge.height()) // 2, self._badge)

        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(self._accent)
        painter.drawEllipse(left + 15, h // 2 + 5, 4, 4)

        font = QtGui.QFont()
        font.setPointSize(9)
        font.setBold(True)
        painter.setFont(font)
        painter.setPen(COLOR_FG)
        text_rect = QtCore.QRectF(w / 3.0, 0.0, w * 3.0 / 5.0, float(h))
        painter.drawText(text_rect, QtCore.Qt.AlignCenter, self._label)

    def enterEvent(self, event: QtCore.QEvent) -> None:
        super().enterEvent(event)
        self._opacity = 0.94
        self.update()

    def leaveEvent(self, event: QtCore.QEvent) -> None:
        super().leaveEvent(event)
        if not self._gesture.active:
            self._opacity = 0.68
            self.update()

    def mousePressEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.LeftButton:
            gp = event.globalPos()
            self._gesture.begin((gp.x(), gp.y()), (self.x(), self.y()))
            event.accept()
        elif event.button() == QtCore.Qt.RightButton:
            event.accept()

    def mouseMoveEvent(self, event: QtGui.QMouseEvent) -> None:
        if not self._gesture.active:
            return
        if not (event.buttons() & QtCore.Qt.LeftButton):
            self._gesture.cancel()
            self.unsetCursor()
            return
        gp = event.globalPos()
        desired = self._gesture.move((gp.x(), gp.y()), threshold=4)
        if self._gesture.dragging:
            self.setCursor(QtCore.Qt.SizeAllCursor)
            self.move(desired[0], desired[1])

    def hideEvent(self, event: QtGui.QHideEvent) -> None:
        if self._gesture.active:
            self._gesture.cancel()
            self.unsetCursor()
        self._opacity = 0.68
        super().hideEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent) -> None:
        if event.button() == QtCore.Qt.RightButton:
            self._menu.popup(event.globalPos())
            event.accept()
            return
        if event.button() == QtCore.Qt.LeftButton and self._gesture.active:
            gp = event.globalPos()
            was_dragging = self._gesture.dragging
            is_click = self._gesture.end((gp.x(), gp.y()), threshold=4)
            self.unsetCursor()
            if was_dragging:
                clamped = self._clamp((self.x(), self.y()))
                self.move(clamped[0], clamped[1])
                self._on_moved(clamped)
            elif is_click and not self._busy:
                self._on_activate()
            event.accept()


class HotkeyCaptureDialog(QtWidgets.QDialog):
    """Modal hotkey capture dialog mirroring src/HotkeyDialog.cs."""

    def __init__(
        self,
        current: Optional[HotkeyBinding],
        apply_fn: Callable[[HotkeyBinding], Tuple[bool, Optional[str]]],
        parent: Optional[QtWidgets.QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self._apply_fn = apply_fn
        self.setWindowTitle(Strings.t("设置快捷键", "Set Hotkey"))
        self.setFixedSize(360, 175)
        self.setWindowFlags(self.windowFlags() | QtCore.Qt.WindowStaysOnTopHint)

        layout = QtWidgets.QVBoxLayout(self)
        self._prompt = QtWidgets.QLabel(
            Strings.t(
                "请直接按下新的快捷键组合：\nCtrl / Alt / Shift + 字母或数字，或 F1–F24（F12 除外）\n按 Esc 关闭。",
                "Press a new hotkey combination:\nCtrl / Alt / Shift + letter/digit, or F1–F24 (except F12).\nPress Esc to close.",
            )
        )
        self._prompt.setWordWrap(True)
        layout.addWidget(self._prompt)

        self._current_lbl = QtWidgets.QLabel(
            Strings.t(
                f"当前快捷键：{current or '未注册'}",
                f"Current hotkey: {current or 'None'}",
            )
        )
        layout.addWidget(self._current_lbl)

        self._status_lbl = QtWidgets.QLabel("")
        self._status_lbl.setWordWrap(True)
        self._status_lbl.setStyleSheet("color: #d9534f;")
        layout.addWidget(self._status_lbl)

        btn_row = QtWidgets.QHBoxLayout()
        self._reset_btn = QtWidgets.QPushButton(
            Strings.t(f"恢复默认 ({DEFAULT_HOTKEY})", f"Default ({DEFAULT_HOTKEY})")
        )
        self._reset_btn.clicked.connect(self._on_reset)
        self._close_btn = QtWidgets.QPushButton(Strings.t("关闭", "Close"))
        self._close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._reset_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._close_btn)
        layout.addLayout(btn_row)

    def _try_apply(self, binding: HotkeyBinding) -> None:
        ok, err = self._apply_fn(binding)
        if ok:
            self.accept()
        else:
            self._status_lbl.setText(err or Strings.t("设置失败。", "Failed."))

    def _on_reset(self) -> None:
        self._try_apply(DEFAULT_HOTKEY)

    def keyPressEvent(self, event: QtGui.QKeyEvent) -> None:
        if event.key() == QtCore.Qt.Key_Escape:
            self.reject()
            return
        if event.key() in (
            QtCore.Qt.Key_Control,
            QtCore.Qt.Key_Shift,
            QtCore.Qt.Key_Alt,
            QtCore.Qt.Key_Meta,
        ):
            return
        binding = _qt_key_to_binding(event)
        if binding is None:
            self._status_lbl.setText(
                Strings.t(
                    "无效按键：请用 Ctrl/Alt/Shift + 字母/数字，或 F1–F24（F12 除外）。",
                    "Invalid key: use Ctrl/Alt/Shift + letter/digit, or F1-F24 (except F12).",
                )
            )
            return
        self._try_apply(binding)


class _DesktopNotifier(QtCore.QObject):
    """Persistent D-Bus org.freedesktop.Notifications client with click-to-focus support."""

    def __init__(
        self,
        on_clicked: Callable[[], None],
        icon_path: Optional[str],
        tray: QtWidgets.QSystemTrayIcon,
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__()
        self._on_clicked = on_clicked
        self._icon_path = icon_path or ""
        self._tray = tray
        self._log_fn = log_fn
        self._last_id: int = 0
        self._clickable_id: int = 0
        self._bus = None
        if HAS_QT_DBUS:
            bus = QtDBus.QDBusConnection.sessionBus()
            if bus.isConnected():
                self._bus = bus
                bus.connect(
                    "org.freedesktop.Notifications",
                    "/org/freedesktop/Notifications",
                    "org.freedesktop.Notifications",
                    "ActionInvoked",
                    self._on_action_invoked,
                )
                bus.connect(
                    "org.freedesktop.Notifications",
                    "/org/freedesktop/Notifications",
                    "org.freedesktop.Notifications",
                    "NotificationClosed",
                    self._on_notification_closed,
                )

    def show_turn_notification(self, title: str, body: str) -> None:
        if self._bus is not None and HAS_QT_DBUS:
            try:
                replaces = QtDBus.QDBusArgument()
                replaces.add(self._last_id, QtCore.QMetaType.UInt)

                actions = QtDBus.QDBusArgument()
                actions.beginArray(QtCore.QMetaType.QString)
                actions.add("default")
                actions.add(Strings.t("切回炉石", "Focus Hearthstone"))
                actions.endArray()

                msg = QtDBus.QDBusMessage.createMethodCall(
                    "org.freedesktop.Notifications",
                    "/org/freedesktop/Notifications",
                    "org.freedesktop.Notifications",
                    "Notify",
                )
                msg.setArguments([
                    "HRL",
                    replaces,
                    self._icon_path,
                    title,
                    body,
                    actions,
                    {"sound-name": "message-new-instant"},
                    5000,
                ])
                reply = self._bus.call(msg)
                if reply.type() == QtDBus.QDBusMessage.ReplyMessage and reply.arguments():
                    nid = reply.arguments()[0]
                    if isinstance(nid, int) and nid > 0:
                        self._last_id = nid
                        self._clickable_id = nid
                    return
                if self._log_fn:
                    self._log_fn(f"QtDBus Notify failed: {reply.errorMessage()}")
            except Exception as exc:
                if self._log_fn:
                    self._log_fn(f"QtDBus Notify exception: {exc}")

        self._tray.showMessage(
            title,
            body,
            QtWidgets.QSystemTrayIcon.Information,
            5000,
        )

    @QtCore.pyqtSlot(QtDBus.QDBusMessage)
    def _on_action_invoked(self, msg: QtDBus.QDBusMessage) -> None:
        args = msg.arguments()
        if len(args) >= 2 and int(args[0]) == self._clickable_id and str(args[1]) == "default":
            self._clickable_id = 0
            self._last_id = 0
            self._on_clicked()

    @QtCore.pyqtSlot(QtDBus.QDBusMessage)
    def _on_notification_closed(self, msg: QtDBus.QDBusMessage) -> None:
        args = msg.arguments()
        if len(args) >= 1 and int(args[0]) == self._last_id:
            self._last_id = 0


class HrlController(QtCore.QObject):
    """Main desktop coordinator connecting tray, floating button, hotkeys, TurnReminder, and actions."""

    _action_finished = QtCore.pyqtSignal(object)  # ActionOutcome
    _hotkey_triggered = QtCore.pyqtSignal()
    _game_window_changed = QtCore.pyqtSignal(object)  # GameWindowSnapshot
    _turn_notify_requested = QtCore.pyqtSignal(str, str)

    def __init__(self, app: QtWidgets.QApplication, smoke: bool = False) -> None:
        super().__init__()
        self._app = app
        self._smoke = smoke
        self._data_dir = data_dir()
        self._prefs_path = self._data_dir / "overlay.ini"
        self._launcher_cmd_path = self._data_dir / "launcher-cmd.txt"
        self._logger = RotatingLogger(self._data_dir / "reconnect-lite.log")
        self._prefs = OverlayPreferences.load(self._prefs_path)

        if self._prefs.language is not None:
            Strings.current = self._prefs.language

        self._busy_lock = threading.Lock()
        self._busy = False
        self._last_action_mono = 0.0
        self._stop_event = threading.Event()
        self._retention_timer: Optional[QtCore.QTimer] = None
        self._last_game_snapshot = GameWindowSnapshot()
        self._dialog_open = False

        self._action_finished.connect(self._on_action_finished)
        self._hotkey_triggered.connect(self.trigger_disconnect)
        self._game_window_changed.connect(self._on_game_window_changed)
        self._turn_notify_requested.connect(self._show_turn_notification)

        self._menu = QtWidgets.QMenu()
        self._menu.aboutToHide.connect(self._on_menu_about_to_hide)
        self._build_menu()

        self._floating = FloatingButton(
            on_activate=self.trigger_disconnect,
            on_moved=self._on_button_moved,
            menu=self._menu,
            saved_position=self._prefs.position,
        )
        self._floating.clamp_position = self._clamp_floating_position

        self._tray = QtWidgets.QSystemTrayIcon(_build_app_icon(), self._app)
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.messageClicked.connect(self._focus_hearthstone_from_notification)
        self._tray.show()

        self._window_tracker: Optional[X11GameWindowTracker] = (
            None
            if self._smoke
            else X11GameWindowTracker(
                on_changed=lambda snap: self._game_window_changed.emit(snap),
                log_fn=self._logger.write,
            )
        )
        if self._window_tracker is not None:
            self._window_tracker.set_enabled(self._prefs.attach_to_game)

        self._hotkeys = X11HotkeyManager(
            callback=lambda: self._hotkey_triggered.emit(),
            log_fn=self._logger.write,
        )
        ok, err = self._hotkeys.try_change(self._prefs.hotkey, persist=None)
        if not ok and err:
            self._logger.write(f"Initial hotkey registration warning: {err}")

        icon_path = _find_icon_path()
        icon_str = str(icon_path) if icon_path is not None else None
        self._notifier = _DesktopNotifier(
            on_clicked=self._focus_hearthstone_from_notification,
            icon_path=icon_str,
            tray=self._tray,
            log_fn=self._logger.write,
        )
        self._alerter = X11WindowAlerter(
            log_fn=self._logger.write,
            notify_callback=self._request_turn_notification,
            icon_path=icon_str,
        )
        self._turn_monitor = TurnReminderMonitor(
            alert_callback=self._alerter.alert_turn_start,
            log_fn=self._logger.write,
        )
        self._turn_monitor.configure(
            self._prefs.flash_on_turn,
            self._prefs.notify_on_turn,
            self._prefs.focus_on_turn,
        )

        self.refresh_localized_text()
        self._apply_overlay_presentation()

        if not self._smoke:
            self._start_log_retention_schedule()
        else:
            QtCore.QTimer.singleShot(800, self.quit_app)

    def _build_menu(self) -> None:
        self._act_disconnect = self._menu.addAction("")
        self._act_disconnect.triggered.connect(self.trigger_disconnect)

        self._menu.addSeparator()

        self._act_show_btn = self._menu.addAction("")
        self._act_show_btn.setCheckable(True)
        self._act_show_btn.setChecked(self._prefs.enabled)
        self._act_show_btn.triggered.connect(self._toggle_floating_button)

        self._act_attach = self._menu.addAction("")
        self._act_attach.setCheckable(True)
        self._act_attach.setChecked(self._prefs.attach_to_game)
        self._act_attach.triggered.connect(self._toggle_attach_to_game)

        self._act_hotkey = self._menu.addAction("")
        self._act_hotkey.triggered.connect(self._open_hotkey_dialog)

        self._menu.addSeparator()

        self._act_flash = self._menu.addAction("")
        self._act_flash.setCheckable(True)
        self._act_flash.setChecked(self._prefs.flash_on_turn)
        self._act_flash.triggered.connect(self._toggle_flash_on_turn)

        self._act_notify = self._menu.addAction("")
        self._act_notify.setCheckable(True)
        self._act_notify.setChecked(self._prefs.notify_on_turn)
        self._act_notify.triggered.connect(self._toggle_notify_on_turn)

        self._act_focus = self._menu.addAction("")
        self._act_focus.setCheckable(True)
        self._act_focus.setChecked(self._prefs.focus_on_turn)
        self._act_focus.triggered.connect(self._toggle_focus_on_turn)

        self._menu.addSeparator()

        self._act_close_hs = self._menu.addAction("")
        self._act_close_hs.triggered.connect(self.trigger_close_hs)

        self._act_restart_hs = self._menu.addAction("")
        self._act_restart_hs.triggered.connect(self.trigger_restart_hs)

        self._act_launcher_cfg = self._menu.addAction("")
        self._act_launcher_cfg.triggered.connect(self._configure_launcher_cmd)

        self._menu.addSeparator()

        self._act_diag = self._menu.addAction("")
        self._act_diag.triggered.connect(self._save_diagnostics)

        self._lang_menu = self._menu.addMenu("Language / 语言")
        self._act_lang_zh = self._lang_menu.addAction("中文")
        self._act_lang_zh.setCheckable(True)
        self._act_lang_zh.triggered.connect(lambda: self._set_language(UiLanguage.ZH))

        self._act_lang_en = self._lang_menu.addAction("English")
        self._act_lang_en.setCheckable(True)
        self._act_lang_en.triggered.connect(lambda: self._set_language(UiLanguage.EN))

        self._menu.addSeparator()

        self._act_exit = self._menu.addAction("")
        self._act_exit.triggered.connect(self.quit_app)

    def refresh_localized_text(self) -> None:
        hk = self._hotkeys.current or self._prefs.hotkey
        self._act_disconnect.setText(
            Strings.t(f"断开对局连接 ({hk})", f"Disconnect Match ({hk})")
        )
        self._act_show_btn.setText(Strings.t("显示悬浮按钮", "Show Floating Button"))
        self._act_attach.setText(
            Strings.t("吸附到炉石窗口", "Attach to Hearthstone Window")
        )
        self._act_hotkey.setText(Strings.t("设置快捷键...", "Set Hotkey..."))
        self._act_flash.setText(
            Strings.t("到我回合：任务栏闪烁", "My Turn: Flash Taskbar")
        )
        self._act_notify.setText(
            Strings.t("到我回合：系统通知", "My Turn: System Notification")
        )
        self._act_focus.setText(
            Strings.t("到我回合：强制切回炉石", "My Turn: Focus Hearthstone")
        )
        self._act_close_hs.setText(
            Strings.t("只关闭炉石（强制）", "Close Hearthstone Only")
        )
        self._act_restart_hs.setText(Strings.t("重启炉石", "Restart Hearthstone"))
        self._act_launcher_cfg.setText(
            Strings.t("设置战网启动命令...", "Set Launcher Command...")
        )
        self._act_diag.setText(Strings.t("保存连接诊断", "Save Diagnostics"))
        self._act_exit.setText(Strings.t("退出", "Exit"))

        self._act_lang_zh.setChecked(Strings.current == UiLanguage.ZH)
        self._act_lang_en.setChecked(Strings.current == UiLanguage.EN)

        self._tray.setToolTip(
            Strings.t(
                f"HRL 炉石拔线 ({hk})",
                f"HRL Hearthstone Reconnect ({hk})",
            )
        )
        self._floating.refresh_language()

    def _on_tray_activated(self, reason: QtWidgets.QSystemTrayIcon.ActivationReason) -> None:
        if reason == QtWidgets.QSystemTrayIcon.DoubleClick:
            self.trigger_disconnect()

    def _qt_screens(self) -> List[Tuple[Rect, float]]:
        qt_screens: List[Tuple[Rect, float]] = []
        for scr in QtGui.QGuiApplication.screens():
            g = scr.geometry()
            dpr = float(scr.devicePixelRatio())
            qt_screens.append(
                (Rect(g.left(), g.top(), g.right() + 1, g.bottom() + 1), dpr if dpr > 0.0 else 1.0)
            )
        return qt_screens

    def _scaled_game_bounds(self) -> Optional[Rect]:
        snap = self._last_game_snapshot
        if not (snap.found and snap.visible and snap.client_bounds is not None):
            return None
        return RelativeOverlayPlacement.physical_rect_to_qt(
            snap.client_bounds, self._qt_screens()
        )

    def _scaled_occluders(self) -> List[Rect]:
        snap = self._last_game_snapshot
        if not snap.occluder_rects:
            return []
        screens = self._qt_screens()
        return [
            RelativeOverlayPlacement.physical_rect_to_qt(r, screens)
            for r in snap.occluder_rects
        ]

    def _clamp_floating_position(self, desired: Tuple[int, int]) -> Tuple[int, int]:
        if self._window_tracker is not None and self._prefs.attach_to_game:
            bounds = self._scaled_game_bounds()
            if bounds is not None:
                _, _, clamped = RelativeOverlayPlacement.from_screen(
                    desired, bounds, (self._floating.width(), self._floating.height())
                )
                return clamped
        return OverlayPlacement.clamp(
            desired,
            (self._floating.width(), self._floating.height()),
            self._floating._screen_rects(),
        )

    def _on_menu_about_to_hide(self) -> None:
        if self._window_tracker is not None:
            self._window_tracker.request_refresh()
        QtCore.QTimer.singleShot(80, self._apply_overlay_presentation)

    def _on_game_window_changed(self, snapshot: GameWindowSnapshot) -> None:
        self._last_game_snapshot = snapshot
        self._apply_overlay_presentation()

    def _apply_overlay_presentation(self) -> None:
        if not self._prefs.enabled:
            if self._floating.isVisible():
                self._floating.hide()
            return

        if self._window_tracker is None or not self._prefs.attach_to_game:
            if not self._floating.is_dragging:
                desired = self._prefs.position or (self._floating.x(), self._floating.y())
                clamped = OverlayPlacement.clamp(
                    desired,
                    (self._floating.width(), self._floating.height()),
                    self._floating._screen_rects(),
                )
                self._floating.move_programmatically(clamped)
            if not self._floating.isVisible():
                self._floating.show()
            return

        bounds = self._scaled_game_bounds()
        # Use self._menu.isVisible() directly instead of an aboutToShow flag:
        # GNOME ubuntu-appindicators emits aboutToShow over DBusMenu without
        # ever showing QMenu or emitting aboutToHide, which would stick open.
        own_ui = self._menu.isVisible() or self._dialog_open or self._floating.is_dragging
        focus_allowed = self._last_game_snapshot.game_focused or (
            self._floating.isVisible()
            and (self._last_game_snapshot.own_process_focused or own_ui)
        )
        should_show = RelativeOverlayPlacement.should_show(
            self._prefs.enabled,
            self._prefs.attach_to_game,
            bounds is not None,
            focus_allowed,
        )
        if should_show and bounds is not None:
            btn_size = (self._floating.width(), self._floating.height())
            target_pos = (
                (self._floating.x(), self._floating.y())
                if self._floating.is_dragging
                else RelativeOverlayPlacement.to_screen(
                    bounds, btn_size, self._prefs.rel_x, self._prefs.rel_y
                )
            )
            if not own_ui and RelativeOverlayPlacement.is_occluded(
                target_pos, btn_size, self._scaled_occluders()
            ):
                if self._floating.isVisible():
                    self._floating.hide()
                return
            if not self._floating.is_dragging:
                self._floating.move_programmatically(target_pos)
            if not self._floating.isVisible():
                self._floating.show()
        else:
            if self._floating.isVisible():
                self._floating.hide()

    def _on_button_moved(self, pos: Tuple[int, int]) -> None:
        if self._window_tracker is not None and self._prefs.attach_to_game:
            bounds = self._scaled_game_bounds()
            if bounds is not None:
                rx, ry, clamped = RelativeOverlayPlacement.from_screen(
                    pos, bounds, (self._floating.width(), self._floating.height())
                )
                self._prefs.rel_x = rx
                self._prefs.rel_y = ry
                self._floating.move_programmatically(clamped)
                self._prefs.save(self._prefs_path)
                return
        self._prefs.position = pos
        self._prefs.save(self._prefs_path)

    def _toggle_floating_button(self, checked: bool) -> None:
        self._prefs.enabled = bool(checked)
        self._prefs.save(self._prefs_path)
        self._apply_overlay_presentation()

    def _toggle_attach_to_game(self, checked: bool) -> None:
        self._prefs.attach_to_game = bool(checked)
        self._prefs.save(self._prefs_path)
        if self._window_tracker is not None:
            self._window_tracker.set_enabled(self._prefs.attach_to_game)
        if not self._prefs.attach_to_game:
            self._last_game_snapshot = GameWindowSnapshot()
        self._apply_overlay_presentation()

    def _toggle_flash_on_turn(self, checked: bool) -> None:
        self._prefs.flash_on_turn = bool(checked)
        self._prefs.save(self._prefs_path)
        self._turn_monitor.configure(
            self._prefs.flash_on_turn,
            self._prefs.notify_on_turn,
            self._prefs.focus_on_turn,
        )

    def _toggle_notify_on_turn(self, checked: bool) -> None:
        self._prefs.notify_on_turn = bool(checked)
        self._prefs.save(self._prefs_path)
        self._turn_monitor.configure(
            self._prefs.flash_on_turn,
            self._prefs.notify_on_turn,
            self._prefs.focus_on_turn,
        )

    def _toggle_focus_on_turn(self, checked: bool) -> None:
        self._prefs.focus_on_turn = bool(checked)
        self._prefs.save(self._prefs_path)
        self._turn_monitor.configure(
            self._prefs.flash_on_turn,
            self._prefs.notify_on_turn,
            self._prefs.focus_on_turn,
        )

    def _request_turn_notification(self, title: str, body: str) -> bool:
        self._turn_notify_requested.emit(title, body)
        return True

    def _show_turn_notification(self, title: str, body: str) -> None:
        self._notifier.show_turn_notification(title, body)

    def _focus_hearthstone_from_notification(self) -> None:
        ok = self._alerter.focus_current_hearthstone()
        self._logger.write(f"TURN NOTIFICATION CLICKED focus={ok}")

    def _set_language(self, lang: UiLanguage) -> None:
        Strings.current = lang
        self._prefs.language = lang
        self._prefs.save(self._prefs_path)
        self.refresh_localized_text()

    def _open_hotkey_dialog(self) -> None:
        self._hotkeys.suppressed = True
        self._dialog_open = True
        try:
            def apply_fn(binding: HotkeyBinding) -> Tuple[bool, Optional[str]]:
                def persist() -> bool:
                    old = self._prefs.hotkey
                    self._prefs.hotkey = binding
                    if not self._prefs.save(self._prefs_path):
                        self._prefs.hotkey = old
                        return False
                    return True

                ok, err = self._hotkeys.try_change(binding, persist=persist)
                if ok:
                    self.refresh_localized_text()
                return ok, err

            dlg = HotkeyCaptureDialog(self._hotkeys.current or self._prefs.hotkey, apply_fn)
            dlg.exec_()
        finally:
            self._dialog_open = False
            self._hotkeys.suppressed = False
            if self._window_tracker is not None:
                self._window_tracker.request_refresh()
            self._apply_overlay_presentation()

    def _configure_launcher_cmd(self) -> None:
        self._dialog_open = True
        try:
            cur = load_launcher_command(self._launcher_cmd_path)
            cur_text = " ".join(cur) if cur else ""
            text, ok = QtWidgets.QInputDialog.getText(
                None,
                Strings.t("设置战网启动命令", "Set Launcher Command"),
                Strings.t(
                    "重启炉石时执行的命令（例如 faugus-launcher --game <game-id>）：",
                    "Command to run when restarting Hearthstone (e.g. faugus-launcher --game <game-id>):",
                ),
                QtWidgets.QLineEdit.Normal,
                cur_text,
            )
            if ok and text.strip():
                if not save_launcher_command(self._launcher_cmd_path, text):
                    self._floating.show_feedback(Strings.t("无效", "Err"), False)
        finally:
            self._dialog_open = False
            if self._window_tracker is not None:
                self._window_tracker.request_refresh()
            self._apply_overlay_presentation()

    def _save_diagnostics(self) -> None:
        report = build_diagnostics_report()
        diag_path = self._data_dir / "diagnostics.txt"
        try:
            self._data_dir.mkdir(parents=True, exist_ok=True)
            diag_path.write_text(report, encoding="utf-8")
            self._logger.write(f"Saved diagnostics to {diag_path}")
            self._floating.show_feedback(Strings.t("已保存", "Saved"), True)
        except OSError as exc:
            self._logger.write(f"Diagnostics save failed: {exc}")
            self._floating.show_feedback(Strings.t("失败", "Fail"), False)

    def _run_serialized_action(
        self,
        busy_label: str,
        fn: Callable[[], ActionOutcome],
    ) -> None:
        now = time.monotonic()
        with self._busy_lock:
            if self._busy or (now - self._last_action_mono) < 2.0:
                return
            self._busy = True
            self._last_action_mono = now

        self._set_actions_enabled(False)
        self._floating.set_busy(busy_label)

        def worker() -> None:
            try:
                outcome = fn()
            except Exception as exc:
                self._logger.write(f"Action exception: {exc}")
                outcome = ActionOutcome(False, Strings.t("异常", "Err"), str(exc))
            self._action_finished.emit(outcome)

        threading.Thread(target=worker, daemon=True).start()

    def _on_action_finished(self, outcome: ActionOutcome) -> None:
        with self._busy_lock:
            self._busy = False
            self._last_action_mono = time.monotonic()
        self._set_actions_enabled(True)
        self._floating.show_feedback(outcome.badge, outcome.ok)

    def _set_actions_enabled(self, enabled: bool) -> None:
        self._act_disconnect.setEnabled(enabled)
        self._act_close_hs.setEnabled(enabled)
        self._act_restart_hs.setEnabled(enabled)

    def trigger_disconnect(self) -> None:
        self._run_serialized_action(
            Strings.t("拔线中", "Drop..."),
            lambda: disconnect_match(log_fn=self._logger.write),
        )

    def trigger_close_hs(self) -> None:
        self._run_serialized_action(
            Strings.t("关闭中", "Close"),
            lambda: close_hearthstone(log_fn=self._logger.write),
        )

    def trigger_restart_hs(self) -> None:
        self._run_serialized_action(
            Strings.t("重启中", "Relaunch"),
            lambda: restart_hearthstone(
                self._launcher_cmd_path,
                log_fn=self._logger.write,
                stop_event=self._stop_event,
            ),
        )

    def _start_log_retention_schedule(self) -> None:
        def run_cleanup() -> None:
            def worker() -> None:
                try:
                    procs = find_hearthstone_processes()
                    if len(procs) != 1 or procs[0].game_dir is None:
                        return
                    logs_dir = procs[0].game_dir / "Logs"
                    res = LogRetention.clean(
                        logs_dir,
                        procs[0].start_time_utc,
                        stop_event=self._stop_event,
                    )
                    if res.deleted_files > 0 or res.skipped_files > 0:
                        self._logger.write(
                            f"LogRetention: before={res.before_bytes} remaining={res.remaining_bytes} "
                            f"deleted={res.deleted_files} skipped={res.skipped_files}"
                        )
                except Exception as exc:
                    self._logger.write(f"LogRetention error: {exc}")

            threading.Thread(target=worker, daemon=True).start()

        QtCore.QTimer.singleShot(5000, run_cleanup)
        self._retention_timer = QtCore.QTimer(self)
        self._retention_timer.setInterval(30 * 60 * 1000)
        self._retention_timer.timeout.connect(run_cleanup)
        self._retention_timer.start()

    def quit_app(self) -> None:
        self._stop_event.set()
        if self._window_tracker is not None:
            self._window_tracker.dispose()
        self._turn_monitor.stop()
        self._hotkeys.dispose()
        self._tray.hide()
        self._floating.close()
        self._app.quit()
