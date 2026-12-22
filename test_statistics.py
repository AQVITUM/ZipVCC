"""The retrieval counters are global, optional and safe to update concurrently."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import codex_vcc as vcc


class StatisticsTests(unittest.TestCase):
    def setUp(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(vcc, "HOME", home))
        self.root = home / "vcc"
        self.root.mkdir(mode=0o700)
        self.path = self.root / "statistics.json"

    def test_only_aggregate_counts(self):
        vcc.count_retrieval("unknown")
        self.assertFalse(self.path.exists())
        vcc.count_retrieval("search", matched=True)
        vcc.count_retrieval("search")
        vcc.count_retrieval("search", failed=True)
        vcc.count_retrieval("read")
        vcc.count_retrieval("read", failed=True)
        self.assertEqual(json.loads(self.path.read_bytes()),
                         dict(searches=3, matches=1, reads=2, failures=2))
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.assertLess(self.path.stat().st_size, 256)

    def test_bad_data_and_untrusted_paths_are_left_alone(self):
        self.path.touch(mode=0o600)
        for raw in (b"{", b"[]", b"{} " * 100,
                    b'{"searches":false,"matches":0,"reads":0,"failures":0}'):
            self.path.write_bytes(raw)
            vcc.count_retrieval("read")
            self.assertEqual(self.path.read_bytes(), raw)
        self.path.unlink()
        target = self.root.parent / "other"
        self.path.symlink_to(target)
        vcc.count_retrieval("read")
        self.assertTrue(self.path.is_symlink())
        self.assertFalse(target.exists())
        self.path.unlink()
        self.root.chmod(0o755)
        vcc.count_retrieval("read")
        self.assertFalse(self.path.exists())

    def test_read_only_storage_and_contended_lock_do_not_block_retrieval(self):
        with patch.object(vcc, "save", side_effect=PermissionError):
            vcc.count_retrieval("search")
        with patch.object(fcntl, "flock", side_effect=BlockingIOError):
            vcc.count_retrieval("read")
        self.assertFalse(self.path.exists())
        vcc.count_retrieval("read")
        self.assertEqual(json.loads(self.path.read_bytes())["reads"], 1)

    def test_parallel_writers(self):
        code = ("import codex_vcc as vcc\n"
                "for _ in range(10): vcc.count_retrieval('search', matched=True)")
        workers = [subprocess.Popen([sys.executable, "-B", "-c", code],
                                    cwd=Path(vcc.__file__).parent,
                                    env=dict(os.environ, CODEX_HOME=str(vcc.HOME)))
                   for _ in range(4)]
        self.assertEqual([p.wait(timeout=10) for p in workers], [0] * 4)
        self.assertEqual(json.loads(self.path.read_bytes()),
                         dict(searches=40, matches=40, reads=0, failures=0))
