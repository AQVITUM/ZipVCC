"""Automatic candidate selection against the existing contentless trigram index."""
from pathlib import Path
import tempfile
import unittest

import archive_index as index
from test_codex_vcc import TRIGRAM


@unittest.skipUnless(TRIGRAM, "SQLite trigram indexing unavailable")
class IndexTests(unittest.TestCase):
    def build(self, rows):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "archive.sqlite"
        index.update(path, {}, rows, [], [])
        return path, index.checksum(path)

    def test_identifiers_keep_punctuation_and_both_ends(self):
        path, digest = self.build({
            1: "installed v0.8.0-a955b36b3c2d",
            2: "src/Main.py",
            3: "other/Main.py",
            4: "src/LongDirectory/config.json",
            5: "src/LongDirectory/config.toml",
            6: 'prüfen 检查路径 a"b',
        })
        for term, row in (("0.8", 1), ("0.8.0", 1), ("a955b36", 1), ("src/main.py", 2),
                          ("src/LongDirectory/config.toml", 5), ("PRÜFEN", 6), ("检查路径", 6), ('a"b', 6)):
            self.assertEqual(index.prompt_candidates(path, digest, [term]), {row}, term)
        self.assertIsNone(index.prompt_candidates(path, "wrong", ["0.8"]))
        self.assertIsNone(index.prompt_candidates(path, digest, ["ab"]))
        self.assertIsNone(index.candidates(path, digest, "0.8", 0))

    def test_early_decision_and_middle_overlap_survive_repeated_terms(self):
        rows = {n: ("exec: harbor" if n % 2 else "exec: migration") for n in range(1, 200)}
        rows[1] = "user: Keep harbor paused."
        rows[80] = "assistant: Confirmed harbor migration on Friday."
        lines = index.prompt_candidates(*self.build(rows), ["harbor", "migration"])
        self.assertTrue({1, 80, 198, 199}.issubset(lines))
        self.assertLessEqual(len(lines), 2 * 11 + 16)

    def test_compaction_finds_version_in_old_tool_rows_after_append(self):
        path, _ = self.build({})
        index.update(path, {}, {1: "exec: installed v0.8.0"}, [(1, "exec", "")], [])
        rows = {n: "exec: later" for n in range(2, 300)}
        selected = index.update(path, {}, rows, [(n, "exec", "") for n in rows], ["0.8"])
        self.assertEqual(selected[1], "exec")
