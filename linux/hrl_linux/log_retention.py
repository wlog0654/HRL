"""Bounded historical Hearthstone Logs cleanup mirroring src/LogRetention.cs."""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from .connection_selector import parse_session_dir_timestamp

DEFAULT_HIGH_WATERMARK = 256 * 1024 * 1024  # 256 MiB
DEFAULT_LOW_WATERMARK = 192 * 1024 * 1024   # 192 MiB


@dataclass
class LogCleanupResult:
    before_bytes: int = 0
    remaining_bytes: int = 0
    deleted_files: int = 0
    skipped_files: int = 0


@dataclass
class _Session:
    directory: Path
    started_utc: datetime
    dir_ctime_utc: float


@dataclass
class _Candidate:
    file_path: Path
    length: int
    mtime_ns: int


def _is_safe_path(path: Path) -> bool:
    """Reject any symlink along path or its ancestors up to root."""
    cur = path
    while True:
        try:
            if cur.is_symlink():
                return False
        except OSError:
            return False
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return True


class LogRetention:
    @staticmethod
    def clean(
        root: Path,
        active_start_utc: datetime,
        high: int = DEFAULT_HIGH_WATERMARK,
        low: int = DEFAULT_LOW_WATERMARK,
        stop_event: Optional[threading.Event] = None,
    ) -> LogCleanupResult:
        if low < 0 or high <= low:
            raise ValueError("Invalid log retention watermarks.")
        directory = Path(os.path.abspath(str(root)))
        if directory.name.lower() != "logs":
            raise ValueError("Expected Hearthstone Logs directory.")
        if stop_event is not None and stop_event.is_set():
            return LogCleanupResult()

        result = LogCleanupResult()
        if not directory.is_dir() or not _is_safe_path(directory):
            return result

        sessions: List[_Session] = []
        try:
            entries = list(directory.iterdir())
        except OSError:
            return result

        for folder in entries:
            if stop_event is not None and stop_event.is_set():
                return result
            if folder.is_symlink() or not folder.is_dir():
                continue
            started = parse_session_dir_timestamp(folder.name)
            if started is None:
                continue
            try:
                st = folder.lstat()
            except OSError:
                continue
            sessions.append(
                _Session(directory=folder, started_utc=started, dir_ctime_utc=st.st_mtime)
            )

        if not sessions:
            return result

        newest_utc = max(s.started_utc for s in sessions)
        cutoff_ts = active_start_utc.timestamp() - 10.0

        candidates: List[_Candidate] = []
        for session in sorted(sessions, key=lambda s: s.started_utc):
            if stop_event is not None and stop_event.is_set():
                return result
            keep = (
                session.started_utc == newest_utc
                or session.started_utc.timestamp() >= cutoff_ts
                or session.dir_ctime_utc >= cutoff_ts
            )
            try:
                files = list(session.directory.iterdir())
            except OSError:
                continue

            file_stats = []
            for f in files:
                try:
                    if f.is_symlink() or not f.is_file():
                        continue
                    if f.suffix.lower() != ".log":
                        continue
                    st = f.lstat()
                    file_stats.append((st.st_mtime_ns, st.st_size, f))
                except OSError:
                    continue

            file_stats.sort(key=lambda item: item[0])
            for mtime_ns, length, f in file_stats:
                result.before_bytes += length
                if not keep:
                    candidates.append(_Candidate(file_path=f, length=length, mtime_ns=mtime_ns))

        result.remaining_bytes = result.before_bytes
        if result.before_bytes <= high:
            return result

        for cand in candidates:
            if stop_event is not None and stop_event.is_set():
                break
            if result.remaining_bytes <= low:
                break
            try:
                if not _is_safe_path(cand.file_path.parent):
                    result.skipped_files += 1
                    continue
                st = cand.file_path.lstat()
                if (
                    cand.file_path.is_symlink()
                    or not cand.file_path.is_file()
                    or st.st_size != cand.length
                    or st.st_mtime_ns != cand.mtime_ns
                ):
                    result.skipped_files += 1
                    continue
                cand.file_path.unlink()
                result.deleted_files += 1
                result.remaining_bytes -= cand.length
            except OSError:
                result.skipped_files += 1

        return result
