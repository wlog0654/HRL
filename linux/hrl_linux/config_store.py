"""Atomic preferences persistence, drag/placement geometry, rotating log, and single-instance lock."""

from __future__ import annotations

import fcntl
import math
import os
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from .strings import UiLanguage, format_lang, try_parse

MOD_ALT = 1
MOD_CTRL = 2
MOD_SHIFT = 4

_VALID_NORMAL_KEYS = (
    {chr(c) for c in range(ord("A"), ord("Z") + 1)}
    | {str(d) for d in range(10)}
)
_VALID_FN_KEYS = {f"F{n}" for n in range(1, 25) if n != 12}


@dataclass(frozen=True)
class HotkeyBinding:
    key: str  # e.g. "R", "0", "F9"
    modifiers: int  # bitmask: Alt=1, Ctrl=2, Shift=4

    @property
    def is_valid(self) -> bool:
        if (self.modifiers & ~7) != 0:
            return False
        k = self.key.upper()
        if k in _VALID_FN_KEYS:
            return True
        if k in _VALID_NORMAL_KEYS and self.modifiers != 0:
            return True
        return False

    def same_as(self, other: Optional["HotkeyBinding"]) -> bool:
        return (
            other is not None
            and self.key.upper() == other.key.upper()
            and self.modifiers == other.modifiers
        )

    def __str__(self) -> str:
        parts = []
        if self.modifiers & MOD_CTRL:
            parts.append("Ctrl")
        if self.modifiers & MOD_ALT:
            parts.append("Alt")
        if self.modifiers & MOD_SHIFT:
            parts.append("Shift")
        parts.append(self.key.upper())
        return "+".join(parts)


DEFAULT_HOTKEY = HotkeyBinding(key="R", modifiers=MOD_CTRL | MOD_SHIFT)


@dataclass(frozen=True)
class Rect:
    left: int
    top: int
    right: int
    bottom: int


class DragGesture:
    def __init__(self) -> None:
        self.active: bool = False
        self.dragging: bool = False
        self._start: Tuple[int, int] = (0, 0)
        self._origin: Tuple[int, int] = (0, 0)

    def begin(self, pointer: Tuple[int, int], window: Tuple[int, int]) -> None:
        self._start = pointer
        self._origin = window
        self.active = True
        self.dragging = False

    def move(self, pointer: Tuple[int, int], threshold: int = 4) -> Tuple[int, int]:
        if not self.active:
            return self._origin
        dx = pointer[0] - self._start[0]
        dy = pointer[1] - self._start[1]
        if abs(dx) >= max(1, threshold) or abs(dy) >= max(1, threshold):
            self.dragging = True
        return (
            (self._origin[0] + dx, self._origin[1] + dy)
            if self.dragging
            else self._origin
        )

    def end(self, pointer: Tuple[int, int], threshold: int = 4) -> bool:
        if not self.active:
            return False
        self.move(pointer, threshold)
        click = not self.dragging
        self.active = False
        return click

    def cancel(self) -> None:
        self.active = False


class OverlayPlacement:
    @staticmethod
    def clamp(
        desired: Tuple[int, int],
        size: Tuple[int, int],
        areas: Sequence[Rect],
    ) -> Tuple[int, int]:
        if not areas:
            return desired
        w, h = size
        best = areas[0]
        nearest = float("inf")
        for area in areas:
            cx = max(area.left, min(desired[0], max(area.left, area.right - w)))
            cy = max(area.top, min(desired[1], max(area.top, area.bottom - h)))
            dist = (cx - desired[0]) ** 2 + (cy - desired[1]) ** 2
            if dist < nearest:
                nearest = dist
                best = area
        return (
            max(best.left, min(desired[0], max(best.left, best.right - w))),
            max(best.top, min(desired[1], max(best.top, best.bottom - h))),
        )


class RelativeOverlayPlacement:
    DEFAULT_REL_X = 0.96
    DEFAULT_REL_Y = 0.50

    @staticmethod
    def clamp_unit(value: float) -> float:
        if math.isnan(value) or math.isinf(value):
            return 0.5
        return max(0.0, min(1.0, float(value)))

    @classmethod
    def to_screen(
        cls,
        client_bounds: Rect,
        button_size: Tuple[int, int],
        rel_x: float,
        rel_y: float,
    ) -> Tuple[int, int]:
        bw, bh = button_size
        cw = max(0, client_bounds.right - client_bounds.left)
        ch = max(0, client_bounds.bottom - client_bounds.top)
        span_x = max(0, cw - bw)
        span_y = max(0, ch - bh)
        x = client_bounds.left + int(round(cls.clamp_unit(rel_x) * span_x))
        y = client_bounds.top + int(round(cls.clamp_unit(rel_y) * span_y))
        x = max(client_bounds.left, min(x, client_bounds.left + span_x))
        y = max(client_bounds.top, min(y, client_bounds.top + span_y))
        return (x, y)

    @classmethod
    def from_screen(
        cls,
        desired: Tuple[int, int],
        client_bounds: Rect,
        button_size: Tuple[int, int],
    ) -> Tuple[float, float, Tuple[int, int]]:
        bw, bh = button_size
        cw = max(0, client_bounds.right - client_bounds.left)
        ch = max(0, client_bounds.bottom - client_bounds.top)
        span_x = max(0, cw - bw)
        span_y = max(0, ch - bh)
        cx = max(client_bounds.left, min(desired[0], client_bounds.left + span_x))
        cy = max(client_bounds.top, min(desired[1], client_bounds.top + span_y))
        rx = cls.clamp_unit((cx - client_bounds.left) / float(span_x)) if span_x > 0 else 0.0
        ry = cls.clamp_unit((cy - client_bounds.top) / float(span_y)) if span_y > 0 else 0.0
        return rx, ry, (cx, cy)

    @staticmethod
    def should_show(
        enabled: bool,
        attach_to_game: bool,
        has_game_window: bool,
        game_focused_or_own_ui: bool,
    ) -> bool:
        if not enabled:
            return False
        if not attach_to_game:
            return True
        return has_game_window and game_focused_or_own_ui

    @staticmethod
    def is_occluded(
        button_pos: Tuple[int, int],
        button_size: Tuple[int, int],
        occluders: Sequence[Rect],
    ) -> bool:
        """Return True if any higher-stacked window covers the floating button's center."""
        if not occluders:
            return False
        cx = button_pos[0] + button_size[0] / 2.0
        cy = button_pos[1] + button_size[1] / 2.0
        for rect in occluders:
            if rect.left <= cx < rect.right and rect.top <= cy < rect.bottom:
                return True
        return False

    @staticmethod
    def physical_rect_to_qt(
        phys_rect: Rect,
        qt_screens: Sequence[Tuple[Rect, float]],
    ) -> Rect:
        """Convert an X11 physical-pixel rect into Qt5 HiDPI logical coordinates.

        Under Qt5 X11 AA_EnableHighDpiScaling, each QScreen's geometry().topLeft()
        remains in physical root coordinates while width/height are divided by DPR.
        """
        if not qt_screens:
            return phys_rect
        cx = (phys_rect.left + phys_rect.right) / 2.0
        cy = (phys_rect.top + phys_rect.bottom) / 2.0

        chosen_geom, chosen_dpr = qt_screens[0]
        best_dist = float("inf")
        for geom, raw_dpr in qt_screens:
            dpr = raw_dpr if raw_dpr > 0.0 else 1.0
            p_left = geom.left
            p_top = geom.top
            p_right = p_left + (geom.right - geom.left) * dpr
            p_bottom = p_top + (geom.bottom - geom.top) * dpr
            if p_left <= cx < p_right and p_top <= cy < p_bottom:
                chosen_geom, chosen_dpr = geom, dpr
                break
            dx = max(p_left - cx, 0.0, cx - p_right)
            dy = max(p_top - cy, 0.0, cy - p_bottom)
            dist = dx * dx + dy * dy
            if dist < best_dist:
                best_dist = dist
                chosen_geom, chosen_dpr = geom, dpr

        dpr = chosen_dpr if chosen_dpr > 0.0 else 1.0
        if abs(dpr - 1.0) < 0.001:
            return phys_rect
        ox, oy = chosen_geom.left, chosen_geom.top
        return Rect(
            ox + int(round((phys_rect.left - ox) / dpr)),
            oy + int(round((phys_rect.top - oy) / dpr)),
            ox + int(round((phys_rect.right - ox) / dpr)),
            oy + int(round((phys_rect.bottom - oy) / dpr)),
        )


def data_dir() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME", "").strip()
    base = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return base / "HsReconnectLite"


@dataclass
class OverlayPreferences:
    enabled: bool = True
    attach_to_game: bool = True
    position: Optional[Tuple[int, int]] = None
    rel_x: float = RelativeOverlayPlacement.DEFAULT_REL_X
    rel_y: float = RelativeOverlayPlacement.DEFAULT_REL_Y
    hotkey: HotkeyBinding = field(default_factory=lambda: DEFAULT_HOTKEY)
    flash_on_turn: bool = False
    notify_on_turn: bool = False
    focus_on_turn: bool = False
    language: Optional[UiLanguage] = None

    @classmethod
    def load(cls, path: Path) -> "OverlayPreferences":
        prefs = cls()
        try:
            if not path.is_file() or path.stat().st_size > 4096:
                return prefs
            x = y = 0
            has_x = has_y = False
            rel_x = RelativeOverlayPlacement.DEFAULT_REL_X
            rel_y = RelativeOverlayPlacement.DEFAULT_REL_Y
            has_rel_x = has_rel_y = False
            key_name: Optional[str] = None
            mods: Optional[int] = None
            for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
                if "=" not in raw:
                    continue
                k, v = raw.split("=", 1)
                k = k.strip()
                v = v.strip()
                if k == "enabled" and v in ("0", "1"):
                    prefs.enabled = v == "1"
                elif k == "attachToGame" and v in ("0", "1"):
                    prefs.attach_to_game = v == "1"
                elif k == "x":
                    try:
                        x = int(v)
                        has_x = True
                    except ValueError:
                        pass
                elif k == "y":
                    try:
                        y = int(v)
                        has_y = True
                    except ValueError:
                        pass
                elif k == "relX":
                    try:
                        parsed_f = float(v)
                        if not math.isnan(parsed_f) and not math.isinf(parsed_f):
                            rel_x = parsed_f
                            has_rel_x = True
                    except ValueError:
                        pass
                elif k == "relY":
                    try:
                        parsed_f = float(v)
                        if not math.isnan(parsed_f) and not math.isinf(parsed_f):
                            rel_y = parsed_f
                            has_rel_y = True
                    except ValueError:
                        pass
                elif k == "hotkeyKey":
                    key_name = v.upper()
                elif k == "modifiers":
                    try:
                        mods = int(v)
                    except ValueError:
                        pass
                elif k == "flashOnTurn" and v in ("0", "1"):
                    prefs.flash_on_turn = v == "1"
                elif k == "notifyOnTurn" and v in ("0", "1"):
                    prefs.notify_on_turn = v == "1"
                elif k == "focusOnTurn" and v in ("0", "1"):
                    prefs.focus_on_turn = v == "1"
                elif k == "lang":
                    ok, parsed = try_parse(v)
                    if ok:
                        prefs.language = parsed
            if has_x and has_y:
                prefs.position = (x, y)
            if has_rel_x and has_rel_y:
                prefs.rel_x = RelativeOverlayPlacement.clamp_unit(rel_x)
                prefs.rel_y = RelativeOverlayPlacement.clamp_unit(rel_y)
            if key_name is not None and mods is not None:
                candidate = HotkeyBinding(key=key_name, modifiers=mods)
                if candidate.is_valid:
                    prefs.hotkey = candidate
        except OSError:
            pass
        return prefs

    def save(self, path: Path) -> bool:
        tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            lines = [
                f"enabled={'1' if self.enabled else '0'}",
                f"attachToGame={'1' if self.attach_to_game else '0'}",
            ]
            if self.position is not None:
                lines.append(f"x={self.position[0]}")
                lines.append(f"y={self.position[1]}")
            lines.append(f"relX={RelativeOverlayPlacement.clamp_unit(self.rel_x):.4f}")
            lines.append(f"relY={RelativeOverlayPlacement.clamp_unit(self.rel_y):.4f}")
            binding = self.hotkey if (self.hotkey and self.hotkey.is_valid) else DEFAULT_HOTKEY
            lines.append(f"hotkeyKey={binding.key.upper()}")
            lines.append(f"modifiers={binding.modifiers}")
            lines.append(f"flashOnTurn={'1' if self.flash_on_turn else '0'}")
            lines.append(f"notifyOnTurn={'1' if self.notify_on_turn else '0'}")
            lines.append(f"focusOnTurn={'1' if self.focus_on_turn else '0'}")
            if self.language is not None:
                lines.append(f"lang={format_lang(self.language)}")
            tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
            os.replace(tmp, path)
            return True
        except OSError:
            return False
        finally:
            try:
                if tmp.exists():
                    tmp.unlink()
            except OSError:
                pass


class RotatingLogger:
    """Thread-safe local log file rotating at ~1 MiB with one .old backup."""

    def __init__(self, path: Path, max_bytes: int = 1024 * 1024) -> None:
        self._path = path
        self._max_bytes = max_bytes
        self._lock = threading.Lock()

    def write(self, message: str) -> None:
        ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        line = f"[{ts}] {message}\n"
        with self._lock:
            try:
                self._path.parent.mkdir(parents=True, exist_ok=True)
                if self._path.is_file() and self._path.stat().st_size >= self._max_bytes:
                    old = self._path.with_name(self._path.name + ".old")
                    os.replace(self._path, old)
                with self._path.open("a", encoding="utf-8") as f:
                    f.write(line)
            except OSError:
                pass


class SingleInstanceLock:
    """File-lock backed single-instance guard (non-blocking flock)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._fd: Optional[int] = None

    def acquire(self) -> bool:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(str(self._path), os.O_CREAT | os.O_RDWR, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                os.close(fd)
                return False
            os.ftruncate(fd, 0)
            os.write(fd, f"{os.getpid()}\n".encode("ascii"))
            self._fd = fd
            return True
        except OSError:
            return False

    def release(self) -> None:
        if self._fd is not None:
            try:
                fcntl.flock(self._fd, fcntl.LOCK_UN)
            except OSError:
                pass
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = None
