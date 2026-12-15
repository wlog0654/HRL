import os
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hrl_linux.log_retention import LogRetention


class LogRetentionTests(unittest.TestCase):
    def test_deletes_oldest_sessions_down_to_low_and_preserves_newest_and_active(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "Logs"
            logs.mkdir()
            now_local = datetime.now().astimezone()
            t1 = now_local - timedelta(hours=3)
            t2 = now_local - timedelta(hours=2)
            t3 = now_local - timedelta(minutes=1)

            for ts, size in ((t1, 1000), (t2, 1000), (t3, 1000)):
                d = logs / ts.strftime("Hearthstone_%Y_%m_%d_%H_%M_%S")
                d.mkdir()
                f = d / "Power.log"
                f.write_bytes(b"a" * size)
                # Backdate directory mtime for old sessions so active cutoff test is deterministic
                old_epoch = ts.timestamp()
                os.utime(f, (old_epoch, old_epoch))
                os.utime(d, (old_epoch, old_epoch))

            res = LogRetention.clean(
                logs,
                active_start_utc=t3.astimezone(timezone.utc),
                high=2500,
                low=1500,
            )
            self.assertEqual(res.before_bytes, 3000)
            self.assertEqual(res.deleted_files, 2)
            self.assertEqual(res.remaining_bytes, 1000)
            # Newest / active session must survive
            self.assertTrue((logs / t3.strftime("Hearthstone_%Y_%m_%d_%H_%M_%S") / "Power.log").exists())

    def test_refuses_non_logs_dir_and_symlinks(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "NotLogs"
            bad.mkdir()
            with self.assertRaises(ValueError):
                LogRetention.clean(bad, datetime.now(timezone.utc), high=100, low=50)

            real_logs = Path(tmp) / "real" / "Logs"
            real_logs.mkdir(parents=True)
            link_logs = Path(tmp) / "Logs"
            link_logs.symlink_to(real_logs)
            res = LogRetention.clean(link_logs, datetime.now(timezone.utc), high=100, low=50)
            self.assertEqual(res.deleted_files, 0)


if __name__ == "__main__":
    unittest.main()
