"""Read-only Power.log turn reminder state machine & monitor.

Faithfully mirrors src/TurnReminder.cs:
- Identifies local player from GameState.DebugPrintPower() / DebugPrintGame() /
  DebugPrintEntityChoices() (Battlegrounds BACON_DUMMY_PLAYER + GameAccountId,
  with Constructed fallback).
- Triggers alerts ONLY when PowerTaskList.DebugPrintPower() advances to
  STEP=MAIN_READY or MAIN_ACTION during the local player's turn (avoids firing
  early during Battlegrounds combat animations).
- Silently replays existing Power.log on initial attach so historical turns never
  false-trigger; advances byte offset only to complete newlines for UTF-8 safety.
- Completely stops background polling when flash, notify, and focus toggles are all off.
"""

from __future__ import annotations

import os
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, List, Optional

from .connection_selector import find_active_log_session_dir
from .proc_tcp import find_hearthstone_processes
from .strings import Strings


@dataclass
class _PlayerRecord:
    entity_id: str
    player_id: str
    has_account: bool
    is_dummy: bool = False
    name: Optional[str] = None


class TurnLogParser:
    def __init__(self) -> None:
        self._players: List[_PlayerRecord] = []
        self._create_player: Optional[_PlayerRecord] = None
        self._in_game_state_create: bool = False
        self._in_task_list_create: bool = False
        self._task_list_create_player_entity_id: Optional[str] = None
        self._task_list_create_step: Optional[str] = None
        self._game_entity_id: Optional[str] = None
        self._local_player_entity_id: Optional[str] = None
        self._local_player_name: Optional[str] = None
        self._current_player_is_local: bool = False
        self._alerted_this_local_turn: bool = False
        self._game_over: bool = False
        self.is_battlegrounds: bool = False
        self.log_truncated: bool = False

    @property
    def local_player_name(self) -> Optional[str]:
        return self._local_player_name

    def reset(self) -> None:
        self._reset_match()
        self._in_game_state_create = False
        self.log_truncated = False

    def _reset_match(self) -> None:
        self._players.clear()
        self._create_player = None
        self._in_game_state_create = True
        self._in_task_list_create = False
        self._task_list_create_player_entity_id = None
        self._task_list_create_step = None
        self._game_entity_id = None
        self._local_player_entity_id = None
        self._local_player_name = None
        self.is_battlegrounds = False
        self._current_player_is_local = False
        self._alerted_this_local_turn = False
        self._game_over = False

    def feed(self, line: str, live: bool) -> bool:
        if not line:
            return False
        if "truncating log, which has reached the size limit" in line.lower():
            self.log_truncated = True
            return False
        idx = line.find("GameState.DebugPrintPower() - ")
        if idx >= 0:
            self._process_game_state_power(line[idx + 30 :].strip())
            return False
        idx = line.find("GameState.DebugPrintGame() - ")
        if idx >= 0:
            self._in_game_state_create = False
            self._create_player = None
            self._process_game_state_game(line[idx + 29 :].strip())
            return False
        idx = line.find("GameState.DebugPrintEntityChoices() - ")
        if idx >= 0:
            self._process_choices(line[idx + 38 :])
            return False
        idx = line.find("PowerTaskList.DebugPrintPower() - ")
        if idx >= 0:
            return self._process_task_list_power(line[idx + 34 :].strip(), live)
        if self._in_task_list_create and "PowerTaskList.DebugDump() - Block End=" in line:
            return self._finish_task_list_create(live)
        return False

    def _process_game_state_power(self, body: str) -> None:
        if body == "CREATE_GAME":
            self._reset_match()
            return
        if not self._in_game_state_create:
            return
        if body.startswith("GameEntity EntityID="):
            self._game_entity_id = self._first_token(body[20:])
            self._create_player = None
            return
        if body.startswith("Player EntityID="):
            self._create_player = self._parse_player_header(body)
            if self._create_player is not None:
                self._players.append(self._create_player)
            return
        if body.startswith("tag="):
            if self._create_player is not None and body == "tag=BACON_DUMMY_PLAYER value=1":
                self._create_player.is_dummy = True
                self.is_battlegrounds = True
            return
        self._in_game_state_create = False
        self._create_player = None
        self._resolve_local_player()

    def _process_game_state_game(self, body: str) -> None:
        if body.startswith("GameType="):
            gtype = body[9:].strip()
            if gtype.upper().startswith("GT_BATTLEGROUNDS"):
                self.is_battlegrounds = True
            return
        if not body.startswith("PlayerID="):
            return
        comma = body.find(", PlayerName=")
        if comma <= 9:
            return
        player_id = body[9:comma].strip()
        name = body[comma + 13 :].strip()
        if not name or name.upper() == "UNKNOWN HUMAN PLAYER":
            return
        for p in self._players:
            if p.player_id == player_id:
                p.name = name
                break
        self._resolve_local_player()

    def _process_choices(self, body: str) -> None:
        start = body.find("Player=")
        if start < 0:
            return
        start += 7
        end = body.find(" TaskList=", start)
        if end <= start:
            return
        name = body[start:end].strip()
        if not name or name.upper() == "UNKNOWN HUMAN PLAYER":
            return
        if not self._local_player_name:
            self._local_player_name = name
            self._resolve_local_player()

    def _process_task_list_power(self, body: str, live: bool) -> bool:
        if body == "CREATE_GAME":
            self._in_task_list_create = True
            self._task_list_create_player_entity_id = None
            self._task_list_create_step = None
            return False
        if self._in_task_list_create:
            if body.startswith("GameEntity EntityID="):
                if not self._game_entity_id:
                    self._game_entity_id = self._first_token(body[20:])
                self._task_list_create_player_entity_id = None
                return False
            if body.startswith("Player EntityID="):
                header = self._parse_player_header(body)
                self._task_list_create_player_entity_id = header.entity_id if header else None
                return False
            if body.startswith("tag="):
                if self._task_list_create_player_entity_id is None and body.startswith("tag=STEP value="):
                    self._task_list_create_step = body[15:].strip()
                elif (
                    self._task_list_create_player_entity_id is not None
                    and body == "tag=CURRENT_PLAYER value=1"
                ):
                    if self._matches_local_player(self._task_list_create_player_entity_id):
                        self._current_player_is_local = True
                return False
            if self._finish_task_list_create(live):
                return True

        if not body.startswith("TAG_CHANGE Entity="):
            return False
        tag_idx = body.find(" tag=", 18)
        if tag_idx <= 18:
            return False
        val_idx = body.find(" value=", tag_idx + 5)
        if val_idx <= tag_idx + 5:
            return False
        entity = body[18:tag_idx].strip()
        tag = body[tag_idx + 5 : val_idx].strip()
        value = body[val_idx + 7 :].strip()

        if self._is_game_entity(entity):
            if tag == "STATE" and value == "COMPLETE":
                self._game_over = True
                self._current_player_is_local = False
                return False
            if tag == "STEP":
                if value == "MAIN_NEXT":
                    self._alerted_this_local_turn = False
                    return False
                if (
                    value in ("MAIN_READY", "MAIN_ACTION")
                    and self._current_player_is_local
                    and not self._game_over
                    and not self._alerted_this_local_turn
                ):
                    self._alerted_this_local_turn = True
                    return live
            return False

        if tag == "PLAYSTATE" and self._matches_local_player(entity):
            if value in ("LOST", "WON", "TIED", "CONCEDED"):
                self._game_over = True
            return False

        if tag == "CURRENT_PLAYER":
            if self._matches_local_player(entity):
                if value == "1":
                    self._current_player_is_local = True
                    self._alerted_this_local_turn = False
                elif value == "0":
                    self._current_player_is_local = False
                    self._alerted_this_local_turn = False
            elif value == "1":
                self._current_player_is_local = False
                self._alerted_this_local_turn = False

        return False

    def _finish_task_list_create(self, live: bool) -> bool:
        self._in_task_list_create = False
        self._task_list_create_player_entity_id = None
        step = self._task_list_create_step
        self._task_list_create_step = None
        if (
            step in ("MAIN_READY", "MAIN_ACTION")
            and self._current_player_is_local
            and not self._game_over
            and not self._alerted_this_local_turn
        ):
            self._alerted_this_local_turn = True
            return live
        return False

    def _resolve_local_player(self) -> None:
        chosen: Optional[_PlayerRecord] = None
        if self._local_player_name:
            for p in self._players:
                if p.name == self._local_player_name:
                    chosen = p
                    break
        if chosen is None and len(self._players) >= 2:
            non_dummy = [p for p in self._players if not p.is_dummy]
            dummy = [p for p in self._players if p.is_dummy]
            if dummy and len(non_dummy) == 1:
                chosen = non_dummy[0]
        if chosen is None and len(self._players) >= 2:
            with_account = [p for p in self._players if p.has_account]
            if len(with_account) == 1:
                chosen = with_account[0]
        if chosen is not None:
            self._local_player_entity_id = chosen.entity_id
            if chosen.name:
                self._local_player_name = chosen.name

    def _is_game_entity(self, entity: str) -> bool:
        return entity == "GameEntity" or (
            bool(self._game_entity_id) and entity == self._game_entity_id
        )

    def _matches_local_player(self, entity: str) -> bool:
        if not entity:
            return False
        if self._local_player_name and entity == self._local_player_name:
            return True
        if self._local_player_entity_id and entity == self._local_player_entity_id:
            return True
        return False

    @staticmethod
    def _parse_player_header(body: str) -> Optional[_PlayerRecord]:
        pid_idx = body.find(" PlayerID=", 16)
        if pid_idx <= 16:
            return None
        entity_id = body[16:pid_idx].strip()
        acc_idx = body.find(" GameAccountId=[", pid_idx + 10)
        if acc_idx <= pid_idx + 10:
            return None
        player_id = body[pid_idx + 10 : acc_idx].strip()
        close_idx = body.find("]", acc_idx + 16)
        has_account = False
        if close_idx > acc_idx + 16:
            acc = body[acc_idx + 16 : close_idx].strip()
            has_account = acc != "hi=0 lo=0"
        return _PlayerRecord(entity_id=entity_id, player_id=player_id, has_account=has_account)

    @staticmethod
    def _first_token(text: str) -> str:
        space = text.find(" ")
        return (text[:space] if space >= 0 else text).strip()


class PowerLogTailer:
    """Newline-aligned incremental UTF-8 tailer for Hearthstone Power.log."""

    def __init__(self) -> None:
        self._parser = TurnLogParser()
        self._current_path: Optional[Path] = None
        self._offset: int = 0
        self._initial_attach: bool = True
        self.truncation_reported: bool = False

    def reset(self) -> None:
        self._parser.reset()
        self._current_path = None
        self._offset = 0
        self._initial_attach = True
        self.truncation_reported = False

    def poll(
        self,
        path: Optional[Path],
        log_fn: Optional[Callable[[str], None]] = None,
    ) -> bool:
        if path is None or not path.is_file() or path.is_symlink():
            if self._current_path is not None:
                self.reset()
            return False

        try:
            st = path.stat()
        except OSError:
            return False

        if self._current_path != path:
            self._parser.reset()
            self._current_path = path
            self._offset = 0
            self._initial_attach = True
            self.truncation_reported = False
        elif st.st_size < self._offset:
            # File truncated / recreated
            self._parser.reset()
            self._offset = 0
            self._initial_attach = False
            self.truncation_reported = False

        if st.st_size <= self._offset:
            self._initial_attach = False
            return False

        try:
            with path.open("rb") as f:
                f.seek(self._offset, os.SEEK_SET)
                chunk = f.read(st.st_size - self._offset)
        except OSError:
            return False

        last_nl = chunk.rfind(b"\n")
        if last_nl < 0:
            return False

        complete = chunk[: last_nl + 1]
        self._offset += len(complete)
        live = not self._initial_attach
        self._initial_attach = False

        fired = False
        text = complete.decode("utf-8", errors="replace")
        for line in text.splitlines():
            if self._parser.feed(line, live=live):
                fired = True

        if self._parser.log_truncated and not self.truncation_reported:
            self.truncation_reported = True
            if log_fn is not None:
                log_fn(
                    Strings.t(
                        "检测到 Power.log 达到 10000KB 上限被截断，本局后续回合提醒可能失效（可在 client.config 设置 Log.FileSizeLimit.Int=-1）。",
                        "Power.log reached Hearthstone's 10000KB truncation limit; further turn alerts in this session may stop.",
                    )
                )
        return fired


class TurnReminderMonitor:
    """Background monitor that stops completely when flash, notify, and focus are all off."""

    def __init__(
        self,
        alert_callback: Callable[[int, bool, bool, bool], None],
        log_fn: Optional[Callable[[str], None]] = None,
        poll_interval_sec: float = 0.5,
    ) -> None:
        self._alert_callback = alert_callback
        self._log_fn = log_fn
        self._poll_interval = poll_interval_sec
        self._lock = threading.Lock()
        self._flash = False
        self._notify = False
        self._focus = False
        self._stop_event: Optional[threading.Event] = None
        self._thread: Optional[threading.Thread] = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._thread is not None and self._thread.is_alive()

    def configure(self, flash: bool, notify: bool, focus: bool) -> None:
        with self._lock:
            self._flash = bool(flash)
            self._notify = bool(notify)
            self._focus = bool(focus)
            enabled = self._flash or self._notify or self._focus
            if enabled and (self._thread is None or not self._thread.is_alive()):
                stop_ev = threading.Event()
                self._stop_event = stop_ev
                self._thread = threading.Thread(
                    target=self._run_loop,
                    args=(stop_ev,),
                    name="hrl-turn-reminder",
                    daemon=True,
                )
                self._thread.start()
            elif not enabled and self._stop_event is not None:
                self._stop_event.set()
                self._stop_event = None
                self._thread = None

    def stop(self) -> None:
        with self._lock:
            self._flash = False
            self._notify = False
            self._focus = False
            if self._stop_event is not None:
                self._stop_event.set()
                self._stop_event = None
            t = self._thread
            self._thread = None
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    def _run_loop(self, stop_ev: threading.Event) -> None:
        tailer = PowerLogTailer()
        while not stop_ev.is_set():
            with self._lock:
                flash = self._flash
                notify = self._notify
                focus = self._focus
            if not (flash or notify or focus):
                break
            try:
                procs = find_hearthstone_processes()
                if len(procs) == 1 and procs[0].game_dir is not None:
                    proc = procs[0]
                    session = find_active_log_session_dir(proc.game_dir, proc.start_time_utc)
                    power_log = (session / "Power.log") if session is not None else None
                    if tailer.poll(power_log, self._log_fn) and not stop_ev.is_set():
                        self._alert_callback(proc.pid, flash, notify, focus)
                else:
                    tailer.reset()
            except Exception as exc:
                if self._log_fn is not None:
                    self._log_fn(f"TurnReminder error: {exc}")
            stop_ev.wait(self._poll_interval)
