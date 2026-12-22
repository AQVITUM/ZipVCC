"""Install or remove the reviewed VCC hooks without replacing unrelated Codex settings."""
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
import tempfile

if sys.version_info < (3, 11) or os.name != "posix":
    sys.exit("ZipVCC requires Python 3.11+ on Linux or macOS")

import tomllib

from server import app_server

ROOT = Path(__file__).resolve().parent
HOME = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").resolve()
CONFIG = HOME / "config.toml"
LEGACY_EVENTS = {"PreCompact": "auto|manual", "SessionStart": "startup|clear|compact|resume",
                 "PostModelRequest": "*"}
EVENTS = {**LEGACY_EVENTS, "SessionStart": "startup|clear|compact|resume|fork", "UserPromptSubmit": "*"}
FLAG = "token_budget = true # codex-vcc\n"
FEATURES = "[features] # codex-vcc\n"
JOIN = "# codex-vcc added a final newline\n"
BEGIN, END = "# >>> codex-vcc\n", "# <<< codex-vcc\n"


def hook_config(command, events=EVENTS):
    text = BEGIN
    for event, matcher in events.items():
        limit = ", additionalContextLimit = 0" if event == "SessionStart" else ""
        text += (f'[[hooks.{event}]]\nmatcher = "{matcher}"\n'
                 f'hooks = [{{ type = "command", command = {json.dumps(command, ensure_ascii=False)}, timeout = 20{limit} }}]\n')
    return text


def reviewed(hooks, config, command):
    selected = [h for h in hooks if h["sourcePath"] == str(config) and h["command"] == command]
    names = {h["eventName"][0].upper() + h["eventName"][1:] for h in selected}
    if len(selected) != len(EVENTS) or names != EVENTS.keys():
        raise RuntimeError("Codex did not discover the expected VCC hooks")
    for h in selected:
        name = h["eventName"][0].upper() + h["eventName"][1:]
        if (EVENTS[name] != (h["matcher"] or "*") or h["handlerType"] != "command"
                or h["additionalContextLimit"] != (0 if name == "SessionStart" else None)
                or h["timeoutSec"] != 20 or not h["enabled"] or h["async"]):
            raise RuntimeError("VCC hook definition mismatch")
    return selected


def trust_text(hooks):
    return "".join(f'[hooks.state.{json.dumps(h["key"], ensure_ascii=False)}]\ntrusted_hash = {json.dumps(h["currentHash"])}\n'
                   for h in hooks)


def read_config():
    if CONFIG.is_symlink():
        raise RuntimeError("Refusing to replace a symlinked config.toml")
    try:
        return CONFIG.read_bytes().decode("utf-8")
    except FileNotFoundError:
        return None


def replace(old, new):
    if new is None:  # Roll back a failed first install.
        if read_config() != old:
            raise RuntimeError("Config changed concurrently")
        CONFIG.unlink()
        return
    tomllib.loads(new)
    out = tempfile.NamedTemporaryFile(dir=HOME, delete=False)
    try:
        with out:
            out.write(new.encode("utf-8"))
        if read_config() != old:
            raise RuntimeError("Config changed concurrently")
        os.replace(out.name, CONFIG)
    finally:
        Path(out.name).unlink(missing_ok=True)


def remove(text):
    if BEGIN not in text:
        if END in text or FLAG in text or "/vcc/" in text and "codex_vcc.py" in text:
            raise RuntimeError("The VCC markers changed. Inspect config.toml before removal.")
        return text
    if text.count(BEGIN) != 1 or text.count(END) != 1 or text.count(FLAG) != 1:
        raise RuntimeError("Inspect the VCC block manually")
    before, _, after = text.partition(BEGIN)
    block, _, rest = after.partition(END)
    # Never discard unrelated hooks or comments added within our markers.
    try:
        hooks = tomllib.loads(block)["hooks"]
        command = hooks["PreCompact"][0]["hooks"][0]["command"]
        state = [{"key": k, "currentHash": v["trusted_hash"]} for k, v in hooks["state"].items()]
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError("Inspect the VCC block manually") from exc
    events = EVENTS if "UserPromptSubmit" in hooks else LEGACY_EVENTS
    if (FLAG not in before or len(state) != len(events) or
            hook_config(command, events) + trust_text(state) != BEGIN + block):
        raise RuntimeError("Unexpected content inside the VCC block")
    clean = before.replace(FLAG, "")
    if FEATURES in clean:
        # If other feature flags were added later, keep their table.
        header = "[features]\n" if tomllib.loads(clean).get("features") else ""
        clean = clean.replace(FEATURES, header, 1)
    if clean.endswith(JOIN):
        clean = clean.removesuffix(JOIN)
        if not rest:
            clean = clean.removesuffix("\n")
    return clean + rest


def enable(clean):
    cfg = tomllib.loads(clean)
    features = cfg.get("features", {})
    if ("token_budget" in features or "hooks" in cfg or features.get("hooks") is False
            or FEATURES in clean or JOIN in clean):
        raise RuntimeError("Existing hooks or context configuration requires review")
    join = bool(clean and not clean.endswith("\n"))
    text = clean + ("\n" if join else "")
    if "features" not in cfg:
        text += FEATURES + FLAG
    else:
        pattern = r"(?m)^[ \t]*\[[ \t]*features[ \t]*\][ \t]*(?:#[^\n]*)?\r?\n"
        text, changes = re.subn(pattern, lambda m: m[0] + FLAG, text)
        if changes != 1:
            raise RuntimeError("Expected one [features] table in config.toml")
    # A header-like line in a multiline TOML string must never be edited.
    cfg.setdefault("features", {})["token_budget"] = True
    if tomllib.loads(text) != cfg:
        raise RuntimeError("Could not safely enable token_budget")
    return text + (JOIN if join else "")


def release_files():
    names = ("codex_vcc.py", "archive_index.py", "recall.py", "vendor/projector.py",
             "LICENSE", "NOTICE", "vendor/LICENSE", "vendor/NOTICE")
    files = {name: (ROOT / name).read_bytes() for name in names}
    # Use the hook interpreter even when the lookup shell has a different PATH.
    launcher = f'exec {shlex.quote(sys.executable)} -ISB "${{0%.sh}}" "$@"\n'
    files["codex_vcc.py.sh"] = launcher.encode()
    return files


def release_name(files=None):
    digest = hashlib.sha256()
    for name, data in (files or release_files()).items():
        digest.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    return "0.10.0-" + digest.hexdigest()[:12]


def write_once(path, data):
    if path.is_symlink():
        raise RuntimeError("Refusing to install through a symlink")
    if path.is_file():
        return
    out = path.open("xb")
    try:
        with out:
            os.fchmod(out.fileno(), 0o600)
            out.write(data)
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def install():
    files = release_files()
    if hashlib.sha256(files["vendor/projector.py"]).hexdigest() != (
            "2a8287825347870de69581d4a2aba58421d3d0a3a8b0fcef81262721768bcd4a"):
        raise RuntimeError("The pinned VCC 0.6.0 projector changed")
    from codex_vcc import private_dir

    old = read_config()
    clean = remove(old or "")
    text = enable(clean)
    base = HOME / "vcc"
    release = base / release_name(files)
    HOME.mkdir(mode=0o700, parents=True, exist_ok=True)
    for directory in (base, release, release / "vendor"):
        private_dir(directory)
    for name, data in files.items():
        dest = release / name
        write_once(dest, data)
        if dest.read_bytes() != data:
            raise RuntimeError("Installed runtime mismatch")
    command = shlex.join([sys.executable, "-ISB", str(release / "codex_vcc.py")])
    print("ZipVCC hook command", command)
    with tempfile.TemporaryDirectory() as tmp:
        tmp_home = Path(tmp).resolve() / "codex"
        tmp_home.mkdir(mode=0o700)
        source = tmp_home / "config.toml"
        source.write_text(hook_config(command), encoding="utf-8")
        with app_server(tmp_home, tmp_home) as app:
            hooks = reviewed(app.hooks(tmp_home), source, command)
        for h in hooks:
            h["key"] = h["key"].replace(str(source), str(CONFIG))
    new = text + hook_config(command) + trust_text(hooks) + END
    if remove(new) != clean:
        raise RuntimeError("Could not safely round-trip the original configuration")
    if new != old:
        write_once(base / "before-vcc.toml", clean.encode("utf-8"))
        replace(old, new)
    try:
        with app_server(ROOT, HOME) as app:
            actual = reviewed(app.hooks(ROOT), CONFIG, command)
            print([(h["eventName"], h["trustStatus"]) for h in actual])
            if any(h["trustStatus"] != "trusted" for h in actual):
                raise RuntimeError("VCC hook trust was not confirmed")
    except BaseException:
        if old != new:
            replace(new, old)
        raise


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["install"]:
        install()
    elif sys.argv[1:] == ["remove"]:
        old = read_config()
        clean = remove(old or "")
        if old is not None and clean != old:
            replace(old, clean)
        print("ZipVCC disabled for new sessions in", HOME)
    else:
        sys.exit("Use configure.py install or configure.py remove")
