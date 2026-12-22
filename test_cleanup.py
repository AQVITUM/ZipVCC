"""Receipt and archive cleanup in a disposable Codex home."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
import zipfile

import codex_vcc as vcc


class CleanupTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(vcc, "HOME", self.home))
        vcc.data_dirs()
        self.sessions = self.home / "sessions"
        self.sessions.mkdir()

    def receipt(self):
        path = self.home / "vcc/checks" / f"{uuid4()}.json"
        vcc.save(path, {"status": "delivered", "checked_at": 123})
        return path

    def test_sweep_removes_standalone_receipts_only_for_detached_chats(self):
        active, compressed, recent, archived, deleted = [self.receipt() for _ in range(5)]
        day = self.sessions / "2026/12/22"
        day.mkdir(parents=True)
        (day / f"rollout-{active.stem}.jsonl").touch()
        (day / f"rollout-{compressed.stem}.jsonl.zst").touch()
        old = self.home / "archived_sessions" / f"rollout-{archived.stem}.jsonl"
        old.parent.mkdir()
        old.touch()
        vcc.sweep_archives(recent.stem)
        self.assertCountEqual(active.parent.iterdir(), [active, compressed, recent])
        self.assertTrue(old.exists())
        self.assertFalse(deleted.exists())

    def test_paired_archive_pending_handoff_and_receipt(self):
        receipt = self.receipt()
        for folder in ("pending", "archives"):
            path = self.home / "vcc" / folder / f"{receipt.stem}.zip"
            with zipfile.ZipFile(path, "w") as archive:
                archive.comment = json.dumps([f"rollout-{receipt.stem}.jsonl", 32]).encode()
            path.with_suffix(".sqlite").touch()
        vcc.save(self.home / "vcc/pending" / receipt.name, {"summary": "fixture"})
        vcc.sweep_archives()
        for folder in ("pending", "archives", "checks"):
            self.assertEqual(list((self.home / "vcc" / folder).iterdir()), [])

    def test_unavailable_or_incomplete_inventory_never_triggers_cleanup(self):
        receipt = self.receipt()
        self.sessions.rmdir()
        vcc.sweep_archives()
        self.assertTrue(receipt.exists())
        self.sessions.mkdir()
        (self.sessions / "linked").symlink_to(self.home, target_is_directory=True)
        vcc.sweep_archives()
        self.assertTrue(receipt.exists())
        with patch.object(vcc, "active_threads", side_effect=PermissionError):
            vcc.sweep_archives()
        self.assertTrue(receipt.exists())

    def test_unrelated_malformed_and_linked_checks_are_untouched(self):
        bad = self.receipt()
        bad.write_bytes(b"{")
        unrelated = self.receipt()
        vcc.save(unrelated, {"other": True})
        named = bad.parent / "other.json"
        vcc.save(named, {"status": "none", "checked_at": 123})
        link = bad.parent / f"{uuid4()}.json"
        link.symlink_to(named)
        vcc.sweep_archives()
        self.assertCountEqual(bad.parent.iterdir(), [bad, unrelated, named, link])
