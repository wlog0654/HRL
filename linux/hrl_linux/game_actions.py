"""Core Hearthstone actions: match disconnect, read-only diagnostics, force close & restart."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import signal
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional, Sequence

from .connection_selector import (
    Connection,
    ConnectionSelector,
    TCP_ESTABLISHED,
    read_goto_game_serve_hint,
)
from .proc_tcp import (
    HearthstoneProcess,
    HelperError,
    default_helper_path,
    destroy_connection,
    enumerate_tcp_connections_for_pid,
    find_hearthstone_processes,
)
from .strings import Strings


@dataclass(frozen=True)
class ActionOutcome:
    ok: bool
    badge: str
    message: str


def _pid_is_still_hearthstone(pid: int) -> bool:
    try:
        comm = Path(f"/proc/{pid}/comm").read_text(encoding="utf-8", errors="replace").strip()
        return comm == "Hearthstone.exe"
    except OSError:
        return False


def disconnect_match(
    helper_path: Optional[Path] = None,
    log_fn: Optional[Callable[[str], None]] = None,
) -> ActionOutcome:
    """Locate the unique Hearthstone match TCP connection and destroy it via Netlink SOCK_DESTROY."""
    procs = find_hearthstone_processes()
    if len(procs) == 0:
        msg = Strings.t("未检测到运行中的炉石传说。", "Hearthstone is not running.")
        return ActionOutcome(False, Strings.t("未运行", "No HS"), msg)
    if len(procs) > 1:
        msg = Strings.t(
            "发现多个炉石进程，无法唯一确定目标。",
            "Multiple Hearthstone processes found; refusing to guess target.",
        )
        return ActionOutcome(False, Strings.t("多进程", "Multi"), msg)

    proc = procs[0]
    log_ip: Optional[str] = None
    log_port: int = 0
    if proc.game_dir is not None:
        log_ip, log_port, _ = read_goto_game_serve_hint(proc.game_dir, proc.start_time_utc)

    rows = enumerate_tcp_connections_for_pid(proc.pid)
    target = ConnectionSelector.select(rows, proc.pid, log_ip, log_port)
    if target is None:
        active = [r for r in rows if r.state == TCP_ESTABLISHED]
        msg = Strings.t(
            f"未找到唯一的对局 TCP 连接（当前活动连接数：{len(active)}，日志线索：{log_ip or '无'}:{log_port}）。",
            f"No unique match TCP connection found (active={len(active)}, log_hint={log_ip or 'none'}:{log_port}).",
        )
        if log_fn:
            log_fn(msg)
        return ActionOutcome(False, Strings.t("无对局", "Idle"), msg)

    try:
        destroy_connection(target, helper_path=helper_path)
    except HelperError as exc:
        if log_fn:
            log_fn(str(exc))
        badge = Strings.t("需授权", "Perm") if exc.exit_code == 2 else Strings.t("失败", "Fail")
        return ActionOutcome(False, badge, str(exc))

    msg = Strings.t(f"已断开对局连接：{target}", f"Disconnected match socket: {target}")
    if log_fn:
        log_fn(msg)
    return ActionOutcome(True, Strings.t("已断", "Done"), msg)


def build_diagnostics_report(helper_path: Optional[Path] = None) -> str:
    """Read-only TCP + log + helper diagnostics (never disconnects any socket)."""
    helper = helper_path or default_helper_path()
    lines = [
        f"HRL Linux Diagnostics - {datetime.now().isoformat(timespec='seconds')}",
        f"Helper: {helper} (exists={helper.is_file()})",
    ]

    # Check capabilities on helper if getcap is available
    getcap = shutil.which("getcap") or "/usr/sbin/getcap"
    if helper.is_file() and os.path.exists(getcap):
        try:
            res = subprocess.run([getcap, str(helper)], capture_output=True, text=True, timeout=3)
            lines.append(f"Helper caps: {(res.stdout or '').strip() or '(none)'}")
        except OSError:
            pass

    procs = find_hearthstone_processes()
    lines.append(f"Hearthstone processes found: {len(procs)}")
    for proc in procs:
        lines.append(f"  PID={proc.pid} comm={proc.comm}")
        lines.append(f"  game_dir={proc.game_dir or '(unresolved)'}")
        lines.append(f"  start_utc={proc.start_time_utc.isoformat()}")
        log_ip: Optional[str] = None
        log_port = 0
        log_src: Optional[Path] = None
        if proc.game_dir is not None:
            log_ip, log_port, log_src = read_goto_game_serve_hint(
                proc.game_dir, proc.start_time_utc
            )
        lines.append(f"  log_hint={log_ip or '(none)'}:{log_port} (source={log_src or 'none'})")
        rows = enumerate_tcp_connections_for_pid(proc.pid)
        active = [r for r in rows if r.state == TCP_ESTABLISHED]
        lines.append(f"  tcp_rows_total={len(rows)} tcp_established={len(active)}")
        for r in active:
            lines.append(f"    ESTAB {r} inode={r.inode}")
        selected = ConnectionSelector.select(rows, proc.pid, log_ip, log_port)
        lines.append(f"  selected_match={selected or '(none)'}")

    return "\n".join(lines) + "\n"


def close_hearthstone(
    timeout_sec: float = 5.0,
    log_fn: Optional[Callable[[str], None]] = None,
) -> ActionOutcome:
    """Force-close verified Hearthstone.exe process(es) without touching Battle.net."""
    procs = find_hearthstone_processes()
    if not procs:
        msg = Strings.t("炉石未运行，无需关闭。", "Hearthstone is not running.")
        return ActionOutcome(True, Strings.t("未运行", "No HS"), msg)

    pids = [p.pid for p in procs]
    for pid in pids:
        if _pid_is_still_hearthstone(pid):
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            except PermissionError as exc:
                return ActionOutcome(False, Strings.t("失败", "Fail"), str(exc))

    deadline = time.monotonic() + timeout_sec
    remaining = [pid for pid in pids if _pid_is_still_hearthstone(pid)]
    while remaining and time.monotonic() < deadline:
        time.sleep(0.15)
        remaining = [pid for pid in remaining if _pid_is_still_hearthstone(pid)]

    for pid in remaining:
        if _pid_is_still_hearthstone(pid):
            try:
                os.kill(pid, signal.SIGKILL)
            except OSError:
                pass

    time.sleep(0.3)
    still_alive = [pid for pid in pids if _pid_is_still_hearthstone(pid)]
    if still_alive:
        msg = Strings.t(
            f"部分炉石进程未能关闭：{still_alive}",
            f"Some Hearthstone processes did not exit: {still_alive}",
        )
        if log_fn:
            log_fn(msg)
        return ActionOutcome(False, Strings.t("失败", "Fail"), msg)

    msg = Strings.t(f"已关闭炉石（PID: {pids}）。", f"Closed Hearthstone (PIDs: {pids}).")
    if log_fn:
        log_fn(msg)
    return ActionOutcome(True, Strings.t("已关", "Closed"), msg)


def detect_default_launcher_command() -> Optional[List[str]]:
    """Best-effort detection of Battle.net launcher command (e.g. Faugus games.json) without hardcoding."""
    faugus_games = Path.home() / ".local" / "share" / "faugus-launcher" / "games.json"
    faugus_bin = shutil.which("faugus-launcher")
    if faugus_bin and faugus_games.is_file():
        try:
            games = json.loads(faugus_games.read_text(encoding="utf-8"))
            if isinstance(games, list):
                for g in games:
                    if not isinstance(g, dict):
                        continue
                    path = str(g.get("path", "")).lower()
                    title = str(g.get("title", "")).lower()
                    gameid = str(g.get("gameid", "")).strip()
                    if gameid and ("battle.net" in path or "battle.net" in title or "hearthstone" in title):
                        return [faugus_bin, "--game", gameid]
        except (OSError, json.JSONDecodeError):
            pass
    return None


def load_launcher_command(config_file: Path) -> Optional[List[str]]:
    """Load saved launcher command argv from launcher-cmd.txt, or auto-detect."""
    if config_file.is_file():
        try:
            raw = config_file.read_text(encoding="utf-8").strip()
            if raw:
                argv = shlex.split(raw)
                if argv:
                    return argv
        except (OSError, ValueError):
            pass
    return detect_default_launcher_command()


def save_launcher_command(config_file: Path, command_line: str) -> bool:
    try:
        argv = shlex.split(command_line.strip())
        if not argv:
            return False
        config_file.parent.mkdir(parents=True, exist_ok=True)
        config_file.write_text(command_line.strip() + "\n", encoding="utf-8")
        return True
    except (OSError, ValueError):
        return False


def restart_hearthstone(
    launcher_config_file: Path,
    log_fn: Optional[Callable[[str], None]] = None,
    stop_event: Optional[object] = None,
) -> ActionOutcome:
    """Close running Hearthstone (if any), wait 3s, and launch via Battle.net/Faugus."""
    argv = load_launcher_command(launcher_config_file)
    if not argv:
        msg = Strings.t(
            f"未找到战网启动命令。请在 {launcher_config_file} 写入启动命令（例如 faugus-launcher --game <id>）。",
            f"No launcher command configured. Save one in {launcher_config_file} (e.g. faugus-launcher --game <id>).",
        )
        return ActionOutcome(False, Strings.t("未配", "Cfg"), msg)

    was_running = bool(find_hearthstone_processes())
    if was_running:
        closed = close_hearthstone(log_fn=log_fn)
        if not closed.ok:
            return closed
        time.sleep(3.0)

    try:
        subprocess.Popen(
            argv,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as exc:
        msg = Strings.t(f"启动战网失败：{exc}", f"Failed to start launcher: {exc}")
        if log_fn:
            log_fn(msg)
        return ActionOutcome(False, Strings.t("失败", "Fail"), msg)

    msg = Strings.t(
        f"已触发重启命令：{' '.join(argv)}",
        f"Triggered launcher command: {' '.join(argv)}",
    )
    if log_fn:
        log_fn(msg)
    return ActionOutcome(True, Strings.t("已启", "Run"), msg)
