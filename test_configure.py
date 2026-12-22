"""Installer contract tests with a temporary home and simulated Codex discovery."""
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
import shlex
import subprocess
import tempfile
import tomllib
import unittest
from unittest.mock import patch

import configure as setup


class InstallerTests(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(root) / "Codex user's home 🚀"
        self.config = self.home / "config.toml"
        self.enterContext(patch.multiple(setup, HOME=self.home, CONFIG=self.config, app_server=self.server))
        self.enterContext(redirect_stdout(StringIO()))
        self.trust = "trusted"

    @contextmanager
    def server(self, cwd, home):
        if home != self.home:  # server.py uses home.parent for the process HOME.
            self.assertNotEqual(home.parent, Path(tempfile.gettempdir()).resolve())
            self.assertEqual(home.parent.stat().st_mode & 0o777, 0o700)
        self.source = home / "config.toml"
        yield self

    def hooks(self, folder):
        cfg = tomllib.loads(self.source.read_text(encoding="utf-8"))
        command = cfg["hooks"]["SessionStart"][0]["hooks"][0]["command"]
        return [dict(sourcePath=str(self.source), command=command, eventName=event,
                     key=f"{self.source}:{event}", currentHash=f"hash-{event}", trustStatus=self.trust,
                     matcher=matcher, handlerType="command", enabled=True, timeoutSec=20,
                     additionalContextLimit=0 if event == "SessionStart" else None, **{"async": False})
                for event, matcher in setup.EVENTS.items()]

    def test_round_trip(self):
        for clean in ("", 'model = "example"', "[features]", "[features] # existing\r\nhooks = true\r\n",
                      'model = "example"\n[features]\nhooks = true\n[other]\nkey = 1\n'):
            with self.subTest(clean=clean):
                self.home.mkdir(exist_ok=True)
                self.config.write_bytes(clean.encode())
                setup.install()
                installed = setup.read_config()
                setup.install()
                self.assertEqual(installed, setup.read_config())
                self.assertEqual(setup.remove(installed), clean)
                self.assertTrue(tomllib.loads(installed)["features"]["token_budget"])

    def test_upgrade_legacy_three_hook_install(self):
        events = {"PreCompact": "auto|manual", "SessionStart": "startup|clear|compact|resume",
                  "PostModelRequest": "*"}
        self.check_upgrade("0.7.0-f826d8f80834", events)

    def test_upgrade_four_hook_install(self):
        events = {"PreCompact": "auto|manual", "SessionStart": "startup|clear|compact|resume|fork",
                  "PostModelRequest": "*", "UserPromptSubmit": "*"}
        self.check_upgrade("0.8.0-a955b36b3c2d", events)

    def check_upgrade(self, version, events):
        self.home.mkdir()
        clean = 'model = "example"\n[features]\nhooks = true\n'
        command = f"python3 -ISB /home/test/.codex/vcc/{version}/codex_vcc.py"
        state = [{"key": name, "currentHash": "old"} for name in events]
        old = setup.enable(clean) + setup.hook_config(command, events) + setup.trust_text(state) + setup.END
        self.assertEqual(setup.remove(old), clean)
        with self.assertRaises(RuntimeError):
            setup.remove(old.replace("auto|manual", "manual"))
        self.config.write_text(old)
        with patch.object(self, "trust", "untrusted"), self.assertRaisesRegex(RuntimeError, "trust"):
            setup.install()
        self.assertEqual(setup.read_config(), old)
        setup.install()
        new = setup.read_config()
        self.assertEqual(setup.remove(new), clean)
        hooks = tomllib.loads(new)["hooks"]
        self.assertEqual(len(hooks["state"]), 4)
        self.assertEqual(hooks["SessionStart"][0]["matcher"], "startup|clear|compact|resume|fork")
        prompt = hooks["UserPromptSubmit"][0]
        self.assertEqual(prompt["matcher"], "*")
        self.assertIn("/vcc/0.10.0-", prompt["hooks"][0]["command"])
        self.assertNotIn('trusted_hash = "old"', new)
        self.assertNotIn(command, new)
        with self.assertRaises(RuntimeError):
            setup.remove(new.replace("[[hooks.UserPromptSubmit]]", "[[hooks.Extra]]"))

    def test_first_install_and_later_edits(self):
        setup.install()
        cfg = setup.read_config()
        command = tomllib.loads(cfg)["hooks"]["PreCompact"][0]["hooks"][0]["command"]
        script = Path(shlex.split(command)[2])
        self.assertEqual(script.parent, self.home / "vcc" / setup.release_name())
        self.assertTrue((script.parent / "recall.py").is_file())
        for directory in (self.home, self.home / "vcc", script.parent, script.parent / "vendor"):
            self.assertEqual(directory.stat().st_mode & 0o777, 0o700)
        for name, data in setup.release_files().items():
            path = script.parent / name
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        edited = cfg.replace(setup.FLAG, setup.FLAG + "other = true\n") + "[profile]\nx = 2\n"
        self.assertEqual(tomllib.loads(setup.remove(edited)), {"features": {"other": True}, "profile": {"x": 2}})
        with self.assertRaises(RuntimeError):
            setup.remove(cfg.replace(setup.END, "[[hooks.Extra]]\n" + setup.END))

    def test_lookup_preserves_interpreter_flags_and_literal_arguments(self):
        self.home.mkdir()
        python = self.home / "Python '$HOME"
        python.symlink_to(setup.sys.executable)
        with patch.object(setup.sys, "executable", str(python)):
            launcher = self.home / "codex_vcc.py.sh"
            launcher.write_bytes(setup.release_files()[launcher.name])
        launcher.with_suffix("").write_text(
            "import sys\nassert sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode\n"
            "print(sys.argv[1:])\n")
        args = ["search", "Atlas '$HOME' *"]
        result = subprocess.check_output(["/bin/sh", launcher, *args], env={"PATH": ""}, text=True)
        self.assertEqual(result, f"{args}\n")

    def test_notice_only_update_preserves_previous_release(self):
        setup.install()
        old = self.home / "vcc" / setup.release_name()
        files = setup.release_files()
        files["NOTICE"] += b"Updated attribution\n"
        with patch.object(setup, "release_files", return_value=files):
            setup.install()
            new = self.home / "vcc" / setup.release_name()
        self.assertNotEqual(old, new)
        self.assertIn(new.name, setup.read_config())
        self.assertEqual((old / "NOTICE").read_bytes(), (setup.ROOT / "NOTICE").read_bytes())
        self.assertEqual((new / "NOTICE").read_bytes(), files["NOTICE"])

    def test_refuse_shared_or_foreign_directories_without_changing_them(self):
        base = self.home / "vcc"
        release = base / setup.release_name()
        for directory in (base, release, release / "vendor"):
            directory.mkdir(parents=True)
            directory.chmod(0o750)
            with self.subTest(path=directory), self.assertRaises(PermissionError):
                setup.install()
            self.assertEqual(directory.stat().st_mode & 0o777, 0o750)
            self.assertEqual(list(directory.iterdir()), [])
            directory.chmod(0o700)
        with patch.object(setup.os, "getuid", return_value=-1), self.assertRaises(PermissionError):
            setup.install()
        self.assertFalse(self.config.exists())

    def test_failed_writes_leave_no_temporary_or_partial_files(self):
        self.home.mkdir()
        out = tempfile.NamedTemporaryFile(dir=self.home, delete=False)
        with patch.object(tempfile, "NamedTemporaryFile", return_value=out), \
                patch.object(out, "write", side_effect=OSError), self.assertRaises(OSError):
            setup.replace(None, 'model = "new"\n')
        with patch.object(setup.os, "fchmod", side_effect=OSError), self.assertRaises(OSError):
            setup.write_once(self.home / "backup", b"sample")
        self.assertEqual(list(self.home.iterdir()), [])

    def test_conflicts_leave_user_settings_untouched(self):
        self.home.mkdir()
        for text in ("[hooks]\n", "[features]\ntoken_budget = false", "[features]\nhooks = false",
                     "features = {other = true}", 'note = """\n[features]\n"""\nfeatures.other = true'):
            self.config.write_bytes(text.encode())
            with self.subTest(text=text), self.assertRaises(RuntimeError):
                setup.install()
            self.assertEqual(setup.read_config(), text)

    def test_untrusted_rolls_back_existing_and_missing_config(self):
        self.trust = "untrusted"
        for before in ('model = "example"\r\n', None):
            self.home.mkdir(exist_ok=True)
            if before is None:
                self.config.unlink()
            else:
                self.config.write_bytes(before.encode())
            with self.assertRaisesRegex(RuntimeError, "trust"):
                setup.install()
            self.assertEqual(setup.read_config(), before)
            backup = self.home / "vcc/before-vcc.toml"
            self.assertEqual(backup.read_bytes(), b'model = "example"\r\n')
            self.assertEqual(backup.stat().st_mode & 0o777, 0o600)

    def test_concurrent_edit_or_symlink_stops_replace(self):
        self.home.mkdir()
        self.config.write_bytes(b"model = 'new'\n")
        with self.assertRaisesRegex(RuntimeError, "concurrently"):
            setup.replace("", "")
        other = self.home / "other"
        self.config.rename(other)
        self.config.symlink_to(other)
        with self.assertRaisesRegex(RuntimeError, "symlink"):
            setup.replace(other.read_text(), "")
        self.assertEqual(other.read_bytes(), b"model = 'new'\n")
