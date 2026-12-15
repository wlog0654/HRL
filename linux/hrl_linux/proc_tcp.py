"""Linux /proc process discovery, IPv4 TCP socket enumeration, and Netlink SOCK_DESTROY bridge."""

from __future__ import annotations

import os
import socket
import struct
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from .connection_selector import Connection
from .strings import Strings

_CLOCK_TICKS = os.sysconf(os.sysconf_names["SC_CLK_TCK"])


@dataclass(frozen=True)
class HearthstoneProcess:
    pid: int
    comm: str
    cmdline: str
    game_dir: Optional[Path]
    start_time_utc: datetime
    wineprefix: Optional[Path] = None


def _system_boot_time_epoch() -> float:
    try:
        with open("/proc/stat", "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("btime "):
                    return float(line.split()[1])
    except OSError:
        pass
    return time.time()


def _read_proc_start_utc(pid: int, boot_time: float) -> datetime:
    try:
        stat_text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8", errors="replace")
        rparen = stat_text.rfind(")")
        if rparen >= 0:
            fields = stat_text[rparen + 2 :].split()
            # Field 22 in /proc/[pid]/stat is starttime (index 19 after comm)
            start_ticks = int(fields[19])
            epoch = boot_time + (start_ticks / float(_CLOCK_TICKS))
            return datetime.fromtimestamp(epoch, tz=timezone.utc)
    except (OSError, IndexError, ValueError):
        pass
    return datetime.now(tz=timezone.utc)


def _read_proc_environ(pid: int) -> Dict[str, str]:
    env: Dict[str, str] = {}
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
        for entry in raw.split(b"\x00"):
            if b"=" in entry:
                k, v = entry.split(b"=", 1)
                env[k.decode("utf-8", errors="replace")] = v.decode("utf-8", errors="replace")
    except OSError:
        pass
    return env


def _resolve_game_dir(pid: int, cmdline: str, env: Dict[str, str]) -> Optional[Path]:
    # 1. Direct /proc/<pid>/cwd (verified under Proton/Faugus/Wine: points to Hearthstone dir)
    try:
        cwd = Path(os.readlink(f"/proc/{pid}/cwd"))
        if (cwd / "Hearthstone.exe").is_file() or (cwd / "Logs").is_dir():
            return cwd
    except OSError:
        pass

    # 2. Fallback: map Windows path in cmdline against WINEPREFIX / STEAM_COMPAT_DATA_PATH
    prefixes: List[Path] = []
    for key in ("WINEPREFIX", "STEAM_COMPAT_DATA_PATH"):
        val = env.get(key)
        if val:
            p = Path(val)
            prefixes.append(p)
            if (p / "pfx").is_dir():
                prefixes.append(p / "pfx")

    lower_cmd = cmdline.lower()
    idx = lower_cmd.find("hearthstone.exe")
    if idx >= 0:
        # Extract token ending at Hearthstone.exe
        prefix_part = cmdline[: idx + len("Hearthstone.exe")]
        # Trim leading quotes/spaces if any
        for sep in ('"', "'"):
            if sep in prefix_part:
                prefix_part = prefix_part.rsplit(sep, 1)[-1]
        if len(prefix_part) >= 3 and prefix_part[1] == ":" and prefix_part[2] in ("\\", "/"):
            drive = prefix_part[0].lower()
            rel = prefix_part[3:].replace("\\", "/")
            rel_dir = str(Path(rel).parent)
            for pfx in prefixes:
                cand = pfx / f"drive_{drive}" / rel_dir
                if cand.is_dir():
                    return cand

    for pfx in prefixes:
        cand = pfx / "drive_c" / "Program Files (x86)" / "Hearthstone"
        if (cand / "Hearthstone.exe").is_file():
            return cand

    return None


def find_hearthstone_processes(uid: Optional[int] = None) -> List[HearthstoneProcess]:
    """Find running Hearthstone.exe processes owned by the current user."""
    target_uid = os.getuid() if uid is None else uid
    boot_time = _system_boot_time_epoch()
    found: List[HearthstoneProcess] = []

    try:
        entries = os.listdir("/proc")
    except OSError:
        return found

    for name in entries:
        if not name.isdigit():
            continue
        pid = int(name)
        proc_dir = Path(f"/proc/{pid}")
        try:
            st = proc_dir.stat()
            if st.st_uid != target_uid:
                continue
            comm = (proc_dir / "comm").read_text(encoding="utf-8", errors="replace").strip()
            raw_cmd = (proc_dir / "cmdline").read_bytes()
        except OSError:
            continue

        cmdline = " ".join(
            part.decode("utf-8", errors="replace") for part in raw_cmd.split(b"\x00") if part
        )
        # Strict match: comm == Hearthstone.exe OR first argv ends with Hearthstone.exe
        first_arg = raw_cmd.split(b"\x00", 1)[0].decode("utf-8", errors="replace")
        is_hs = comm == "Hearthstone.exe" or (
            first_arg.lower().endswith("\\hearthstone.exe")
            or first_arg.lower().endswith("/hearthstone.exe")
            or first_arg.lower() == "hearthstone.exe"
        )
        if not is_hs:
            continue
        # Exclude helper launchers like "Hearthstone Beta Launcher.exe"
        if "beta launcher" in cmdline.lower():
            continue

        env = _read_proc_environ(pid)
        wp = env.get("WINEPREFIX") or env.get("STEAM_COMPAT_DATA_PATH")
        game_dir = _resolve_game_dir(pid, cmdline, env)
        found.append(
            HearthstoneProcess(
                pid=pid,
                comm=comm,
                cmdline=cmdline,
                game_dir=game_dir,
                start_time_utc=_read_proc_start_utc(pid, boot_time),
                wineprefix=Path(wp) if wp else None,
            )
        )
    return found


def _decode_proc_ipv4(hex_addr: str) -> str:
    val = int(hex_addr, 16)
    return socket.inet_ntoa(struct.pack("<I", val))


def list_pid_socket_inodes(pid: int) -> Set[int]:
    inodes: Set[int] = set()
    fd_dir = Path(f"/proc/{pid}/fd")
    try:
        for entry in fd_dir.iterdir():
            try:
                target = os.readlink(entry)
            except OSError:
                continue
            if target.startswith("socket:[") and target.endswith("]"):
                try:
                    inodes.add(int(target[8:-1]))
                except ValueError:
                    pass
    except OSError:
        pass
    return inodes


def parse_proc_net_tcp(text: str, inode_to_pid: Dict[int, int]) -> List[Connection]:
    """Parse /proc/net/tcp lines and attribute rows to PIDs via socket inode mapping."""
    rows: List[Connection] = []
    for i, line in enumerate(text.splitlines()):
        if i == 0:
            continue
        parts = line.split()
        if len(parts) < 10:
            continue
        try:
            l_ip_hex, l_port_hex = parts[1].split(":")
            r_ip_hex, r_port_hex = parts[2].split(":")
            state = int(parts[3], 16)
            inode = int(parts[9])
        except (ValueError, IndexError):
            continue
        pid = inode_to_pid.get(inode)
        if pid is None:
            continue
        rows.append(
            Connection(
                pid=pid,
                local_ip=_decode_proc_ipv4(l_ip_hex),
                local_port=int(l_port_hex, 16),
                remote_ip=_decode_proc_ipv4(r_ip_hex),
                remote_port=int(r_port_hex, 16),
                state=state,
                inode=inode,
            )
        )
    return rows


def enumerate_tcp_connections_for_pid(pid: int) -> List[Connection]:
    inodes = list_pid_socket_inodes(pid)
    if not inodes:
        return []
    inode_map = {ino: pid for ino in inodes}
    try:
        text = Path("/proc/net/tcp").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    return parse_proc_net_tcp(text, inode_map)


def default_helper_path() -> Path:
    override = os.environ.get("HRL_SOCK_HELPER", "").strip()
    if override:
        return Path(override)
    here = Path(__file__).resolve().parent.parent
    candidates = [
        Path.home() / ".local" / "libexec" / "hrl-sock-destroy",
        Path("/usr/local/libexec/hrl-sock-destroy"),
        here / "build" / "hrl-sock-destroy",
    ]
    for c in candidates:
        if c.is_file():
            return c
    return candidates[-1]


class HelperError(RuntimeError):
    def __init__(self, message: str, exit_code: int = 1):
        super().__init__(message)
        self.exit_code = exit_code


def destroy_connection(conn: Connection, helper_path: Optional[Path] = None) -> None:
    """Invoke hrl-sock-destroy to terminate a single verified IPv4 TCP connection."""
    helper = helper_path or default_helper_path()
    if not helper.is_file():
        raise HelperError(
            Strings.t(
                f"找不到断线组件 {helper}，请先运行 make 编译。",
                f"Socket helper not found at {helper}; run `make` first.",
            ),
            exit_code=127,
        )

    proc = subprocess.run(
        [
            str(helper),
            str(conn.pid),
            conn.local_ip,
            str(conn.local_port),
            conn.remote_ip,
            str(conn.remote_port),
        ],
        capture_output=True,
        text=True,
        timeout=5,
        check=False,
    )
    if proc.returncode == 0:
        return
    stderr = (proc.stderr or "").strip()
    if proc.returncode == 2:
        raise HelperError(
            Strings.t(
                f"缺少 CAP_NET_ADMIN 权限，请执行一次：sudo setcap cap_net_admin=ep {helper}",
                f"Missing CAP_NET_ADMIN capability. Run once: sudo setcap cap_net_admin=ep {helper}",
            ),
            exit_code=2,
        )
    if proc.returncode == 3:
        raise HelperError(
            Strings.t(
                "目标对局连接已变化或已关闭，未执行断开。",
                "Target match connection changed or already closed.",
            ),
            exit_code=3,
        )
    raise HelperError(
        Strings.t(
            f"断开连接失败（退出码 {proc.returncode}）：{stderr}",
            f"Disconnect failed (exit {proc.returncode}): {stderr}",
        ),
        exit_code=proc.returncode,
    )
