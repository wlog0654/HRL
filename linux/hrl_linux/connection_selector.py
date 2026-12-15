"""Pure-logic match TCP connection selection and bounded log-hint reader.

Mirrors src/ConnectionSelector.cs and Program.cs TryReadLogHint().
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Optional, Tuple

TCP_ESTABLISHED = 1
GAME_PORT_PRIMARY = 3724
LOG_TAIL_MAX_BYTES = 262144  # 256 KiB

_GOTO_GAME_SERVE_RE = re.compile(
    r"Network\.GotoGameServe\(\).*?address=\s*([0-9.]+):(\d+)"
)
_SESSION_DIR_RE = re.compile(
    r"^Hearthstone_(\d{4})_(\d{2})_(\d{2})_(\d{2})_(\d{2})_(\d{2})$"
)


@dataclass(frozen=True)
class Connection:
    pid: int
    local_ip: str
    local_port: int
    remote_ip: str
    remote_port: int
    state: int = TCP_ESTABLISHED
    inode: int = 0

    def __str__(self) -> str:
        return (
            f"PID {self.pid} {self.local_ip}:{self.local_port}"
            f" -> {self.remote_ip}:{self.remote_port}"
        )


class ConnectionSelector:
    @staticmethod
    def select(
        rows: Iterable[Connection],
        pid: int,
        log_ip: Optional[str],
        log_port: int,
    ) -> Optional[Connection]:
        active = [r for r in rows if r.pid == pid and r.state == TCP_ESTABLISHED]
        matches = [r for r in active if r.remote_port == GAME_PORT_PRIMARY]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            exact = [
                r
                for r in matches
                if r.remote_ip == log_ip and r.remote_port == log_port
            ]
            return exact[0] if len(exact) == 1 else None
        # The hint comes specifically from Network.GotoGameServe, not login logs.
        # Game servers can also use 1119. Require an exact, unique live match;
        # never pick another 1119 connection when the hint is stale or absent.
        if not log_ip or log_port <= 0:
            return None
        logged = [
            r
            for r in active
            if r.remote_ip == log_ip and r.remote_port == log_port
        ]
        return logged[0] if len(logged) == 1 else None


def parse_session_dir_timestamp(name: str) -> Optional[datetime]:
    """Parse Hearthstone_YYYY_MM_DD_HH_MM_SS (local time) -> aware UTC datetime."""
    m = _SESSION_DIR_RE.match(name)
    if not m:
        return None
    try:
        local_dt = datetime(
            int(m.group(1)),
            int(m.group(2)),
            int(m.group(3)),
            int(m.group(4)),
            int(m.group(5)),
            int(m.group(6)),
        ).astimezone()
        return local_dt.astimezone(timezone.utc)
    except ValueError:
        return None


def find_active_log_session_dir(
    game_dir: Path,
    process_start_utc: datetime,
) -> Optional[Path]:
    """Return the newest Hearthstone_* session dir started >= process_start_utc - 10s."""
    logs_dir = game_dir / "Logs"
    if not logs_dir.is_dir() or logs_dir.is_symlink():
        return None

    cutoff = process_start_utc.timestamp() - 10.0
    candidates = []
    try:
        for entry in logs_dir.iterdir():
            if entry.is_symlink() or not entry.is_dir():
                continue
            ts = parse_session_dir_timestamp(entry.name)
            try:
                st = entry.stat()
            except OSError:
                continue
            # Prefer parsed session timestamp; fall back to mtime/ctime if close.
            effective = ts.timestamp() if ts is not None else st.st_mtime
            if effective >= cutoff or st.st_mtime >= cutoff:
                candidates.append((effective, entry))
    except OSError:
        return None

    if not candidates:
        return None
    candidates.sort(key=lambda pair: pair[0], reverse=True)
    return candidates[0][1]


def read_goto_game_serve_hint(
    game_dir: Path,
    process_start_utc: datetime,
) -> Tuple[Optional[str], int, Optional[Path]]:
    """Read bounded tail (<=256 KiB) of GameNetLogger.log / Hearthstone.log for match IP:port."""
    session_dir = find_active_log_session_dir(game_dir, process_start_utc)
    if session_dir is None:
        return None, 0, None

    for filename in ("GameNetLogger.log", "Hearthstone.log"):
        log_path = session_dir / filename
        if not log_path.is_file() or log_path.is_symlink():
            continue
        try:
            size = log_path.stat().st_size
            with log_path.open("rb") as f:
                if size > LOG_TAIL_MAX_BYTES:
                    f.seek(size - LOG_TAIL_MAX_BYTES, os.SEEK_SET)
                text = f.read().decode("utf-8", errors="replace")
            hits = _GOTO_GAME_SERVE_RE.findall(text)
            if hits:
                ip, port_s = hits[-1]
                return ip, int(port_s), log_path
        except OSError:
            continue
    return None, 0, session_dir
