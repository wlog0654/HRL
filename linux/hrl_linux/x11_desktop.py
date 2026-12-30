"""X11 desktop integration: global hotkeys (XGrabKey) and EWMH window flash/focus by _NET_WM_PID."""

from __future__ import annotations

import os
import select
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional, Tuple

from .config_store import HotkeyBinding, MOD_ALT, MOD_CTRL, MOD_SHIFT, Rect
from .proc_tcp import find_hearthstone_processes
from .strings import Strings

try:
    from Xlib import X, XK, display as xdisplay, error as xerror, protocol
    HAS_XLIB = True
except ImportError:
    HAS_XLIB = False


def _is_x11_session() -> bool:
    if not HAS_XLIB:
        return False
    return bool(os.environ.get("DISPLAY"))


def _keysym_for_key(key: str) -> int:
    k = key.upper()
    if len(k) == 1 and "A" <= k <= "Z":
        return XK.string_to_keysym(k.lower())
    if len(k) == 1 and "0" <= k <= "9":
        return XK.string_to_keysym(k)
    if k.startswith("F") and k[1:].isdigit():
        return XK.string_to_keysym(k)
    return 0


def _x11_mod_mask(modifiers: int) -> int:
    mask = 0
    if modifiers & MOD_CTRL:
        mask |= X.ControlMask
    if modifiers & MOD_ALT:
        mask |= X.Mod1Mask
    if modifiers & MOD_SHIFT:
        mask |= X.ShiftMask
    return mask


class X11WindowAlerter:
    """Flashes taskbar, sends desktop notification, or focuses Hearthstone matched by _NET_WM_PID."""

    def __init__(
        self,
        log_fn: Optional[Callable[[str], None]] = None,
        notify_callback: Optional[Callable[[str, str], bool]] = None,
        icon_path: Optional[str] = None,
    ) -> None:
        self._log_fn = log_fn
        self._notify_callback = notify_callback
        self._icon_path = icon_path
        self._last_notify_id: Optional[int] = None

    def focus_current_hearthstone(self) -> bool:
        if not _is_x11_session():
            return False
        procs = find_hearthstone_processes()
        if len(procs) != 1:
            return False
        dpy = None
        try:
            dpy = xdisplay.Display()
            root = dpy.screen().root
            win = self._find_window_by_pid(dpy, root, procs[0].pid)
            if win is None:
                return False
            self._focus_window(dpy, root, win)
            dpy.sync()
            return True
        except Exception as exc:
            if self._log_fn:
                self._log_fn(f"X11WindowAlerter focus error: {exc}")
            return False
        finally:
            if dpy is not None:
                try:
                    dpy.close()
                except Exception:
                    pass

    def alert_turn_start(self, pid: int, flash: bool, notify: bool, focus: bool) -> bool:
        if not (flash or notify or focus):
            return False
        if not _is_x11_session():
            if notify:
                return self._send_desktop_notification()
            return False
        dpy = None
        try:
            dpy = xdisplay.Display()
            root = dpy.screen().root
            win = self._find_window_by_pid(dpy, root, pid)
            if win is None:
                return False

            if self._is_foreground_and_visible(dpy, root, win):
                return False

            acted = False
            focused = False
            if focus:
                self._focus_window(dpy, root, win)
                dpy.sync()
                acted = True
                if flash or notify:
                    # Wait briefly; if WM blocked focus stealing, fall back to notification/flash
                    time.sleep(0.08)
                    focused = self._is_foreground_and_visible(dpy, root, win)
                else:
                    return True

            if notify and not focused:
                if self._send_desktop_notification():
                    acted = True

            if flash and not focused:
                self._flash_window(dpy, root, win)
                dpy.sync()
                acted = True

            if acted and self._log_fn:
                self._log_fn(
                    f"TURN ALERT pid={pid} flash={flash and not focused} "
                    f"notify={notify and not focused} focus={focus}"
                )

            return acted
        except Exception as exc:
            if self._log_fn:
                self._log_fn(f"X11WindowAlerter error: {exc}")
            return False
        finally:
            if dpy is not None:
                try:
                    dpy.close()
                except Exception:
                    pass

    def _send_desktop_notification(self) -> bool:
        title = Strings.t("HRL · 到你的回合了", "HRL · Your turn")
        body = Strings.t(
            "炉石传说已进入你的回合（点击切回游戏）",
            "Hearthstone is ready for your turn (click to focus)",
        )
        if self._notify_callback is not None:
            try:
                if self._notify_callback(title, body):
                    return True
            except Exception as exc:
                if self._log_fn:
                    self._log_fn(f"Desktop notification callback failed: {exc}")
        notify_send = shutil.which("notify-send")
        if notify_send:
            # Do NOT pass desktop-entry to short-lived notify-send: GNOME Shell
            # watches the D-Bus sender when source.app is resolved and destroys
            # the notification the millisecond notify-send exits.
            base_cmd = [
                notify_send,
                "-a",
                "HRL",
                "-t",
                "5000",
                "-h",
                "string:sound-name:message-new-instant",
            ]
            if self._icon_path:
                base_cmd.extend(["-i", self._icon_path])

            # Prefer -p / -r (libnotify 0.8+) so the notification stays in the
            # system notification center without piling up duplicate entries.
            replace_cmd = list(base_cmd) + ["-p"]
            if self._last_notify_id is not None:
                replace_cmd.extend(["-r", str(self._last_notify_id)])
            replace_cmd.extend([title, body])
            try:
                res = subprocess.run(
                    replace_cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                    text=True,
                    timeout=3,
                    check=False,
                )
                if res.returncode == 0:
                    out = (res.stdout or "").strip()
                    if out.isdigit():
                        self._last_notify_id = int(out)
                    return True
                # Fallback for older libnotify without -p / -r flags
                plain_cmd = list(base_cmd) + [title, body]
                res2 = subprocess.run(
                    plain_cmd,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=3,
                    check=False,
                )
                if res2.returncode == 0:
                    return True
            except Exception as exc:
                if self._log_fn:
                    self._log_fn(f"notify-send failed: {exc}")
        return False

    @staticmethod
    def _find_window_by_pid(dpy, root, target_pid: int):
        net_client_list = dpy.intern_atom("_NET_CLIENT_LIST")
        net_wm_pid = dpy.intern_atom("_NET_WM_PID")
        prop = root.get_full_property(net_client_list, X.AnyPropertyType)
        if prop is None or not prop.value:
            return None
        for wid in prop.value:
            try:
                w = dpy.create_resource_object("window", int(wid))
                p = w.get_full_property(net_wm_pid, X.AnyPropertyType)
                if p is not None and p.value and int(p.value[0]) == target_pid:
                    return w
            except Exception:
                continue
        return None

    @staticmethod
    def _is_foreground_and_visible(dpy, root, win) -> bool:
        net_active = dpy.intern_atom("_NET_ACTIVE_WINDOW")
        prop = root.get_full_property(net_active, X.AnyPropertyType)
        if prop is None or not prop.value or int(prop.value[0]) != int(win.id):
            return False
        net_wm_state = dpy.intern_atom("_NET_WM_STATE")
        hidden = dpy.intern_atom("_NET_WM_STATE_HIDDEN")
        st = win.get_full_property(net_wm_state, X.AnyPropertyType)
        if st is not None and st.value and hidden in st.value:
            return False
        return True

    @staticmethod
    def _flash_window(dpy, root, win) -> None:
        net_wm_state = dpy.intern_atom("_NET_WM_STATE")
        demands = dpy.intern_atom("_NET_WM_STATE_DEMANDS_ATTENTION")
        ev = protocol.event.ClientMessage(
            window=win,
            client_type=net_wm_state,
            data=(32, [1, demands, 0, 2, 0]),  # _NET_WM_STATE_ADD = 1
        )
        root.send_event(ev, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)

    @staticmethod
    def _focus_window(dpy, root, win) -> None:
        net_wm_state = dpy.intern_atom("_NET_WM_STATE")
        hidden = dpy.intern_atom("_NET_WM_STATE_HIDDEN")
        # Restore if minimized
        unhide = protocol.event.ClientMessage(
            window=win,
            client_type=net_wm_state,
            data=(32, [0, hidden, 0, 2, 0]),  # _NET_WM_STATE_REMOVE = 0
        )
        root.send_event(unhide, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)

        net_active = dpy.intern_atom("_NET_ACTIVE_WINDOW")
        activate = protocol.event.ClientMessage(
            window=win,
            client_type=net_active,
            data=(32, [2, X.CurrentTime, 0, 0, 0]),  # source=2 (pager/utility)
        )
        root.send_event(activate, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)


class X11HotkeyManager:
    """Global X11 hotkey manager with conflict detection, safe rollback, and zero-CPU idle."""

    _LOCK_COMBOS = (0, X.LockMask if HAS_XLIB else 0, X.Mod2Mask if HAS_XLIB else 0, (X.LockMask | X.Mod2Mask) if HAS_XLIB else 0)

    def __init__(
        self,
        callback: Callable[[], None],
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> None:
        self._callback = callback
        self._log_fn = log_fn
        self._lock = threading.Lock()
        self._current: Optional[HotkeyBinding] = None
        self._current_grab: Optional[Tuple[int, int]] = None  # (keycode, mod_mask)
        self.suppressed: bool = False
        self._disposed: bool = False
        self._dpy = None
        self._root = None
        self._wake_r, self._wake_w = os.pipe()
        self._thread: Optional[threading.Thread] = None

        if _is_x11_session():
            try:
                self._dpy = xdisplay.Display()
                self._root = self._dpy.screen().root
                self._root.change_attributes(event_mask=X.KeyPressMask)
                self._thread = threading.Thread(
                    target=self._event_loop, name="hrl-x11-hotkey", daemon=True
                )
                self._thread.start()
            except Exception as exc:
                if self._log_fn:
                    self._log_fn(f"X11 hotkey init failed: {exc}")
                self._dpy = None
                self._root = None

    @property
    def current(self) -> Optional[HotkeyBinding]:
        with self._lock:
            return self._current

    @property
    def available(self) -> bool:
        return self._dpy is not None and not self._disposed

    def _wake(self) -> None:
        try:
            os.write(self._wake_w, b"x")
        except OSError:
            pass

    def _grab_combo(self, keycode: int, mod_mask: int) -> bool:
        grabbed: List[int] = []
        for lock_bits in self._LOCK_COMBOS:
            catcher = xerror.CatchError(xerror.BadAccess)
            self._root.grab_key(
                keycode,
                mod_mask | lock_bits,
                True,
                X.GrabModeAsync,
                X.GrabModeAsync,
                onerror=catcher,
            )
            self._dpy.sync()
            if catcher.get_error() is not None:
                for prev in grabbed:
                    try:
                        self._root.ungrab_key(keycode, mod_mask | prev)
                    except Exception:
                        pass
                self._dpy.sync()
                return False
            grabbed.append(lock_bits)
        return True

    def _ungrab_combo(self, keycode: int, mod_mask: int) -> None:
        for lock_bits in self._LOCK_COMBOS:
            try:
                self._root.ungrab_key(keycode, mod_mask | lock_bits)
            except Exception:
                pass
        try:
            self._dpy.sync()
        except Exception:
            pass

    def try_change(
        self,
        binding: Optional[HotkeyBinding],
        persist: Optional[Callable[[], bool]] = None,
    ) -> Tuple[bool, Optional[str]]:
        if self._disposed:
            return False, Strings.t("快捷键服务已关闭。", "Hotkey service is closed.")
        if binding is None or not binding.is_valid:
            return False, Strings.t(
                "请按 Ctrl / Alt / Shift 加字母或数字，或 F1–F24（F12 除外）。",
                "Press Ctrl / Alt / Shift + a letter or digit, or F1-F24 (except F12).",
            )
        if not self.available:
            return False, Strings.t(
                "当前不是 X11 会话，全局快捷键不可用（仍可使用悬浮按钮与托盘）。",
                "Global hotkeys require X11 (floating button and tray still work).",
            )

        with self._lock:
            if binding.same_as(self._current):
                return True, None
            keysym = _keysym_for_key(binding.key)
            keycode = self._dpy.keysym_to_keycode(keysym) if keysym else 0
            if keycode == 0:
                return False, Strings.t(
                    f"无法映射按键 {binding.key}。",
                    f"Could not map key {binding.key} to X11 keycode.",
                )
            mod_mask = _x11_mod_mask(binding.modifiers)

            if not self._grab_combo(keycode, mod_mask):
                return False, Strings.t(
                    f"快捷键 {binding} 无法注册，可能已被其他程序占用。原快捷键保持不变。",
                    f"Could not register {binding}; it may be in use by another app. Previous hotkey kept.",
                )

            saved = False
            try:
                saved = True if persist is None else bool(persist())
            except Exception:
                saved = False
            if not saved:
                self._ungrab_combo(keycode, mod_mask)
                return False, Strings.t(
                    "设置保存失败，原快捷键保持不变。请检查本地设置目录的写入权限。",
                    "Could not save settings; previous hotkey kept. Check write permissions.",
                )

            old_grab = self._current_grab
            self._current = binding
            self._current_grab = (keycode, mod_mask)
            if old_grab is not None and old_grab != (keycode, mod_mask):
                self._ungrab_combo(old_grab[0], old_grab[1])
            self._wake()
            return True, None

    def _event_loop(self) -> None:
        while not self._disposed and self._dpy is not None:
            try:
                x_fd = self._dpy.fileno()
                rlist, _, _ = select.select([x_fd, self._wake_r], [], [], 1.0)
                if self._wake_r in rlist:
                    try:
                        os.read(self._wake_r, 64)
                    except OSError:
                        pass
                if self._disposed:
                    break
                if x_fd in rlist:
                    with self._lock:
                        while self._dpy.pending_events():
                            ev = self._dpy.next_event()
                            if (
                                ev.type == X.KeyPress
                                and not self.suppressed
                                and self._current_grab is not None
                            ):
                                expected_code, expected_mod = self._current_grab
                                clean_state = ev.state & (X.ControlMask | X.Mod1Mask | X.ShiftMask)
                                if ev.detail == expected_code and clean_state == expected_mod:
                                    cb = self._callback
                                    threading.Thread(target=cb, daemon=True).start()
            except Exception as exc:
                if self._log_fn and not self._disposed:
                    self._log_fn(f"X11 hotkey loop error: {exc}")
                time.sleep(0.2)

    def dispose(self) -> None:
        with self._lock:
            if self._disposed:
                return
            self._disposed = True
            grab = self._current_grab
            self._current_grab = None
            self._current = None
            if grab is not None and self._dpy is not None:
                self._ungrab_combo(grab[0], grab[1])
        self._wake()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        if self._dpy is not None:
            try:
                self._dpy.close()
            except Exception:
                pass
            self._dpy = None
        for fd in (self._wake_r, self._wake_w):
            try:
                os.close(fd)
            except OSError:
                pass


@dataclass(frozen=True)
class GameWindowSnapshot:
    found: bool = False
    visible: bool = False
    game_focused: bool = False
    own_process_focused: bool = False
    client_bounds: Optional[Rect] = None
    occluder_rects: Tuple[Rect, ...] = ()


class X11GameWindowTracker:
    """Event-driven X11 tracker for Hearthstone window visibility, focus, and client geometry."""

    def __init__(
        self,
        on_changed: Callable[[GameWindowSnapshot], None],
        log_fn: Optional[Callable[[str], None]] = None,
        discovery_interval_sec: float = 1.5,
    ) -> None:
        self._on_changed = on_changed
        self._log_fn = log_fn
        self._discovery_interval = discovery_interval_sec
        self._own_pid = os.getpid()
        self._lock = threading.Lock()
        self._enabled = False
        self._disposed = False
        self._stop_event = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._wake_r: Optional[int] = None
        self._wake_w: Optional[int] = None
        self._last_snapshot = GameWindowSnapshot()

    @property
    def current(self) -> GameWindowSnapshot:
        with self._lock:
            return self._last_snapshot

    def set_enabled(self, enabled: bool) -> None:
        with self._lock:
            if self._disposed or self._enabled == enabled:
                return
            self._enabled = enabled
            if enabled:
                if not _is_x11_session():
                    return
                self._stop_event.clear()
                self._wake_r, self._wake_w = os.pipe()
                self._thread = threading.Thread(
                    target=self._run_loop, name="hrl-x11-window-tracker", daemon=True
                )
                self._thread.start()
            else:
                self._stop_locked()

    def request_refresh(self) -> None:
        with self._lock:
            w = self._wake_w
        if w is not None:
            try:
                os.write(w, b"r")
            except OSError:
                pass

    def dispose(self) -> None:
        with self._lock:
            if self._disposed:
                return
            self._disposed = True
            self._enabled = False
            t = self._stop_locked()
        if t is not None and t.is_alive():
            t.join(timeout=1.5)

    def _stop_locked(self) -> Optional[threading.Thread]:
        self._stop_event.set()
        w = self._wake_w
        if w is not None:
            try:
                os.write(w, b"q")
            except OSError:
                pass
        t = self._thread
        self._thread = None
        self._last_snapshot = GameWindowSnapshot()
        return t

    def _emit_if_changed(self, snapshot: GameWindowSnapshot) -> None:
        with self._lock:
            if snapshot == self._last_snapshot:
                return
            self._last_snapshot = snapshot
        self._on_changed(snapshot)

    def _run_loop(self) -> None:
        dpy = None
        try:
            dpy = xdisplay.Display()
            root = dpy.screen().root
            root.change_attributes(event_mask=X.PropertyChangeMask)
            dpy.sync()

            atom_client_list = dpy.intern_atom("_NET_CLIENT_LIST")
            atom_client_stacking = dpy.intern_atom("_NET_CLIENT_LIST_STACKING")
            atom_active = dpy.intern_atom("_NET_ACTIVE_WINDOW")
            atom_wm_pid = dpy.intern_atom("_NET_WM_PID")
            atom_wm_state = dpy.intern_atom("_NET_WM_STATE")
            atom_hidden = dpy.intern_atom("_NET_WM_STATE_HIDDEN")
            atom_wm_type = dpy.intern_atom("_NET_WM_WINDOW_TYPE")
            atom_type_desktop = dpy.intern_atom("_NET_WM_WINDOW_TYPE_DESKTOP")
            atom_type_dock = dpy.intern_atom("_NET_WM_WINDOW_TYPE_DOCK")

            tracked_win = None
            tracked_pid: Optional[int] = None
            tracked_ancestor_ids: set = set()
            last_discovery = 0.0

            def subscribe_window(win) -> set:
                ancestors: set = set()
                try:
                    win.change_attributes(event_mask=X.StructureNotifyMask | X.PropertyChangeMask)
                except Exception:
                    pass
                cur = win
                for _ in range(4):
                    try:
                        tree = cur.query_tree()
                        parent = getattr(tree, "parent", None)
                        if parent is None or int(parent.id) == int(root.id):
                            break
                        parent.change_attributes(event_mask=X.StructureNotifyMask)
                        ancestors.add(int(parent.id))
                        cur = parent
                    except Exception:
                        break
                try:
                    dpy.sync()
                except Exception:
                    pass
                return ancestors

            def resolve_hs_window():
                procs = find_hearthstone_processes()
                if len(procs) != 1:
                    return None, None
                pid = procs[0].pid
                win = X11WindowAlerter._find_window_by_pid(dpy, root, pid)
                return (win, pid) if win is not None else (None, None)

            def read_snapshot(win, pid) -> Tuple[GameWindowSnapshot, bool]:
                if win is None or pid is None:
                    return GameWindowSnapshot(), False
                try:
                    attrs = win.get_attributes()
                    geom = win.get_geometry()
                    # Verify window still belongs to the tracked PID
                    pid_prop = win.get_full_property(atom_wm_pid, X.AnyPropertyType)
                    if pid_prop is not None and pid_prop.value and int(pid_prop.value[0]) != pid:
                        return GameWindowSnapshot(), False
                except Exception:
                    return GameWindowSnapshot(), False

                # Check minimized / unmapped
                if attrs.map_state != X.IsViewable:
                    return GameWindowSnapshot(found=True, visible=False), True
                try:
                    st = win.get_full_property(atom_wm_state, X.AnyPropertyType)
                    if st is not None and st.value and atom_hidden in st.value:
                        return GameWindowSnapshot(found=True, visible=False), True
                except Exception:
                    pass

                if geom.width < 64 or geom.height < 64:
                    return GameWindowSnapshot(found=True, visible=False), True

                try:
                    tr = root.translate_coords(win, 0, 0)
                except Exception:
                    return GameWindowSnapshot(), False

                bounds = Rect(tr.x, tr.y, tr.x + geom.width, tr.y + geom.height)

                game_focused = False
                own_focused = False
                try:
                    active_prop = root.get_full_property(atom_active, X.AnyPropertyType)
                    if active_prop is not None and active_prop.value:
                        active_id = int(active_prop.value[0])
                        if active_id == int(win.id) or active_id in tracked_ancestor_ids:
                            game_focused = True
                        elif active_id != 0:
                            aw = dpy.create_resource_object("window", active_id)
                            ap = aw.get_full_property(atom_wm_pid, X.AnyPropertyType)
                            if ap is not None and ap.value:
                                active_pid = int(ap.value[0])
                                if active_pid == pid:
                                    game_focused = True
                                elif active_pid == self._own_pid:
                                    own_focused = True
                except Exception:
                    pass

                occluders: List[Rect] = []
                try:
                    stack_prop = root.get_full_property(atom_client_stacking, X.AnyPropertyType)
                    if stack_prop is not None and stack_prop.value:
                        stack_ids = [int(wid) for wid in stack_prop.value]
                        target_ids = {int(win.id)} | tracked_ancestor_ids
                        hs_idx = -1
                        for idx, wid in enumerate(stack_ids):
                            if wid in target_ids:
                                hs_idx = idx
                        if hs_idx >= 0:
                            for wid in stack_ids[hs_idx + 1 :]:
                                if wid in target_ids:
                                    continue
                                try:
                                    ow = dpy.create_resource_object("window", wid)
                                    op = ow.get_full_property(atom_wm_pid, X.AnyPropertyType)
                                    if op is not None and op.value:
                                        o_pid = int(op.value[0])
                                        if o_pid == self._own_pid or o_pid == pid:
                                            continue
                                    oattrs = ow.get_attributes()
                                    if oattrs.map_state != X.IsViewable:
                                        continue
                                    ost = ow.get_full_property(atom_wm_state, X.AnyPropertyType)
                                    if ost is not None and ost.value and atom_hidden in ost.value:
                                        continue
                                    owt = ow.get_full_property(atom_wm_type, X.AnyPropertyType)
                                    if owt is not None and owt.value and (
                                        atom_type_desktop in owt.value or atom_type_dock in owt.value
                                    ):
                                        continue
                                    ogeom = ow.get_geometry()
                                    if ogeom.width < 16 or ogeom.height < 16:
                                        continue
                                    otr = root.translate_coords(ow, 0, 0)
                                    occluders.append(
                                        Rect(otr.x, otr.y, otr.x + ogeom.width, otr.y + ogeom.height)
                                    )
                                except Exception:
                                    continue
                except Exception:
                    pass

                return GameWindowSnapshot(
                    found=True,
                    visible=True,
                    game_focused=game_focused,
                    own_process_focused=own_focused,
                    client_bounds=bounds,
                    occluder_rects=tuple(occluders),
                ), True

            while not self._stop_event.is_set():
                now = time.monotonic()
                if tracked_win is None and (now - last_discovery) >= self._discovery_interval:
                    last_discovery = now
                    win, pid = resolve_hs_window()
                    if win is not None:
                        tracked_win = win
                        tracked_pid = pid
                        tracked_ancestor_ids = subscribe_window(win)

                snap, still_valid = read_snapshot(tracked_win, tracked_pid)
                if tracked_win is not None and not still_valid:
                    tracked_win = None
                    tracked_pid = None
                    tracked_ancestor_ids = set()
                    last_discovery = 0.0
                self._emit_if_changed(snap)

                with self._lock:
                    wake_r = self._wake_r
                if wake_r is None or self._stop_event.is_set():
                    break

                if not dpy.pending_events():
                    timeout = self._discovery_interval if tracked_win is None else 2.0
                    rlist, _, _ = select.select([dpy.fileno(), wake_r], [], [], timeout)
                    if wake_r in rlist:
                        try:
                            os.read(wake_r, 64)
                        except OSError:
                            pass
                    if self._stop_event.is_set():
                        break
                # Coalesce all pending X11 events so rapid window drags never lag behind
                need_rediscover = False
                while dpy.pending_events():
                    ev = dpy.next_event()
                    if ev.type == X.DestroyNotify and tracked_win is not None:
                        if int(ev.window.id) == int(tracked_win.id):
                            tracked_win = None
                            tracked_pid = None
                            tracked_ancestor_ids = set()
                            need_rediscover = True
                    elif ev.type == X.ReparentNotify and tracked_win is not None:
                        if int(ev.window.id) == int(tracked_win.id):
                            tracked_ancestor_ids = subscribe_window(tracked_win)
                    elif ev.type == X.PropertyNotify and int(ev.window.id) == int(root.id):
                        if ev.atom == atom_client_list and tracked_win is None:
                            need_rediscover = True
                if need_rediscover:
                    last_discovery = 0.0
        except Exception as exc:
            if self._log_fn and not self._stop_event.is_set():
                self._log_fn(f"X11GameWindowTracker error: {exc}")
        finally:
            if dpy is not None:
                try:
                    dpy.close()
                except Exception:
                    pass
            with self._lock:
                r, w = self._wake_r, self._wake_w
                self._wake_r = None
                self._wake_w = None
            for fd in (r, w):
                if fd is not None:
                    try:
                        os.close(fd)
                    except OSError:
                        pass
