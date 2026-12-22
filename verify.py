"""Offline compatibility test using the installed Codex app server and a loopback provider."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import threading
import tomllib
import zipfile

from configure import BEGIN, CONFIG, END, HOME, ROOT, read_config, release_files, release_name, remove, reviewed
from codex_vcc import HEADER, MAX_BYTES, RECALL_BYTES, RECALL_HEADER, digest, private_dir
from server import app_server, codex_cli


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        calls = self.server.calls
        calls.append(body["input"])
        n = len(calls)
        response = dict(id=f"resp_{n}", object="response", model=body["model"], created_at=1,
                        status="in_progress", output=[])
        if n == 1:
            item = dict(type="function_call", id="fc_fixture", call_id="call_fixture",
                        name="exec_command", status="completed",
                        arguments=json.dumps({"cmd": "cat fixture.log; exit 7", "login": False}))
        else:
            item = dict(type="message", role="assistant", id=f"msg_{n}", status="completed",
                        content=[dict(type="output_text", text=f"fixture complete {n}", annotations=[])])
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()

        def send(kind, **fields):
            data = json.dumps(dict(type=kind, **fields))
            self.wfile.write(f"event: {kind}\ndata: {data}\n\n".encode())

        count = 81000 if self.server.auto and n == 1 else 12000
        usage = dict(input_tokens=count, output_tokens=25, total_tokens=count + 25,
                     input_tokens_details=dict(cached_tokens=0), output_tokens_details=dict(reasoning_tokens=0))
        send("response.created", response=response)
        send("response.output_item.added", output_index=0,
             item=dict(item, arguments="") if n == 1 else dict(item, content=[]))
        send("response.output_item.done", output_index=0, item=item)
        send("response.completed", response=dict(response, status="completed", output=[item], usage=usage))


def run_case(app, server, home, work, auto, release):
    server.auto = auto
    server.calls = []
    info = app.rpc("thread/start", cwd=str(work), approvalPolicy="never", sandbox="read-only",
                   modelProvider="fixture", config={"model_context_window": 150000 if auto else 272000})
    tid = info["thread"]["id"]
    receipt = home / "vcc/checks" / f"{tid}.json"

    def send(text):
        app.complete("turn/start", tid, input=[dict(type="text", text=text, text_elements=[])])

    send("Investigate synthetic fixture 517. " + "north " * 20400 + "Keep route M7. " + "south " * 20600)
    assert len(server.calls) == 2, "unexpected model request"
    assert "Synthetic personalization remains intact." in json.dumps(server.calls[0])
    initial = [part["text"] for item in server.calls[0] if item.get("role") == "developer"
               for part in item.get("content", []) if part.get("text", "").startswith("ZipVCC archives")]
    assert len(initial) == 1 and "search before guessing" in initial[0] and "read N" in initial[0]
    if not auto:
        assert json.loads(receipt.read_bytes())["status"] == "none"
        app.complete("thread/compact/start", tid)
        assert len(server.calls) == 2, "manual compaction contacted the model"
        send("Continue.")
        assert len(server.calls) == 3
        # A second reset must reuse the first generation, without replaying its handoff.
        assert json.loads(receipt.read_bytes())["status"] == "delivered"
        indexed = (home / "vcc/archives" / f"{tid}.sqlite").is_file()
        app.complete("thread/compact/start", tid)
        assert len(server.calls) == 3, "second compaction contacted the model"
        send("Check the original failure.")
        assert len(server.calls) == 4
        if indexed:
            assert json.loads(receipt.read_bytes())["reused_bytes"] > 0, "archive was rebuilt"
        else:
            print("SQLite trigram indexing unavailable. Verified full rebuild and scan fallback.")
    assert not any(i.get("type") == "compaction_trigger" for req in server.calls for i in req)
    texts = [part["text"] for item in server.calls[-1] if item.get("role") == "developer"
             for part in item.get("content", []) if part.get("text", "").startswith(HEADER)]
    assert len(texts) == 1, "expected exactly one VCC summary in the continuation"
    lookup = f'/bin/sh "${{CODEX_HOME:-$HOME/.codex}}/vcc/{release.name}/codex_vcc.py.sh"'
    for guidance in (initial[0], texts[0]):
        assert lookup + " search" in guidance and str(release) not in guidance and sys.executable not in guidance
    assert texts[0].count("Keep route M7.") == 1, "middle of long request lost or duplicated"
    assert all(t in texts[0] for t in ("fixture 517", "FixtureBuildError", "failed (exit 7)"))
    assert texts[0].count("lane XJ-913") == 1, "failed tool output was lost or duplicated"
    assert "hidden-fixture" not in texts[0]
    if not auto:
        # The manual reset follows a completed assistant reply. Check the actual request.
        assert texts[0].count("Continue.") == 1
        for n in (2, 3):
            assert f"fixture complete {n}" in texts[0]
            assert json.dumps(server.calls[-1]).count(f"fixture complete {n}") == 1, "duplicate prior reply"
    check = json.loads(receipt.read_bytes())
    assert check["status"] == "delivered" and check["summary_sha256"] == digest(texts[0])
    assert check["delivered_bytes"] == len(texts[0].encode()) <= check["byte_limit"]
    assert check["byte_limit"] == MAX_BYTES == 48_000
    assert check["delivered_bytes"] > MAX_BYTES - 1_000
    assert json.loads((home / "vcc/last-delivery.json").read_bytes())["status"] == "delivered"
    assert not (home / "vcc/pending" / f"{tid}.json").exists()
    assert not (home / "vcc/pending" / f"{tid}.zip").exists()
    assert not (home / "vcc/pending" / f"{tid}.sqlite").exists()
    with zipfile.ZipFile(home / "vcc/archives" / f"{tid}.zip") as archive:
        assert archive.testzip() is None
        rows = [archive.read(name) for name in archive.namelist()]
        assert sum(b"lane XJ-913" in row for row in rows) == 1
        assert all(b"hidden-fixture" not in row for row in rows)
        assert any(row.count(b"north ") == 20400 and row.count(b"south ") == 20600 for row in rows)
    assert "mark Q-731" not in json.dumps(server.calls[-1]), "probe fact already visible"

    def probe(prompt):
        before = len(server.calls)
        send(prompt)
        assert len(server.calls) == before + 1
        request = server.calls[-1]
        assert "Synthetic personalization remains intact." in json.dumps(request)
        assert any(part.get("text") == prompt for item in request if item.get("role") == "user"
                   for part in item.get("content", [])), "user prompt changed"
        recalls = [part["text"] for item in request if item.get("role") == "developer"
                   for part in item.get("content", []) if part.get("text", "").startswith(RECALL_HEADER)]
        assert all(len(text.encode()) <= RECALL_BYTES and "hidden-fixture" not in text for text in recalls)
        return recalls

    stats = home / "vcc/statistics.json"
    previous = json.loads(stats.read_bytes()) if stats.exists() else {}
    recalls = probe("Find JuniperGate.")
    assert len(recalls) == 1 and "mark Q-731" in recalls[0], "prompt missed archived fact"
    probe("Find JuniperGate again.")
    assert json.dumps(server.calls[-1]).count("mark Q-731") == 1, "duplicate automatic recall"

    def lookup_command(*args):
        result = subprocess.check_output(
            ["/bin/sh", "-c", lookup + ' "$@"', "lookup", *args],
            cwd=work, env=dict(HOME=str(home.parent), CODEX_HOME=str(home), CODEX_THREAD_ID=tid, PATH=""), timeout=10)
        assert b"hidden-fixture" not in result
        return json.loads(result.split(b"\n", 1)[1])

    hit, = lookup_command("search", "lane XJ-913")
    assert "lane XJ-913" in lookup_command("read", str(hit["row"]))["text"]
    totals = json.loads(stats.read_bytes())
    for key, delta in dict(searches=3, matches=3, reads=1, failures=0).items():
        assert totals[key] == previous.get(key, 0) + delta, (key, previous, totals)
    assert "due Tuesday" not in json.dumps(server.calls[-1]), "follow-up answer already visible"
    recalls = probe("What was its deadline?")
    assert any("JuniperGate due Tuesday" in r and "due Friday" not in r for r in recalls), (
        "expected the prior user subject and a synonym in the same passage")
    recalls = probe("Are we on the latest version now and did this recent compact work properly?")
    assert sum("verify live" in text.lower() and "vcc/checks/" in text for text in recalls) == 1, (
        "expected live verification guidance with a thread receipt reference")
    print("Startup guidance, automatic recall, follow-up, deduplication, statistics and live guidance verified")
    print("Automatic" if auto else "Manual × 2", "verified bytes", check["delivered_bytes"], "of", check["byte_limit"])


def verify():
    if not __debug__:
        raise RuntimeError("Run without -O so test assertions are active")
    subprocess.run([codex_cli(), "--version"], check=True, timeout=10)
    subprocess.run([sys.executable, "-B", "-m", "unittest", "discover"],
                   cwd=ROOT, check=True)
    cfg = read_config()
    if not cfg or BEGIN not in cfg:
        raise RuntimeError("ZipVCC is not installed. Use verify.py --preflight to test in isolation.")
    remove(cfg)  # Reject edited hook blocks before copying any commands into the fixture.
    installed = tomllib.loads(cfg)
    assert installed["features"]["token_budget"] is True
    assert installed["features"].get("hooks", True)
    block = cfg.split(BEGIN, 1)[1].split(END, 1)[0]
    command = tomllib.loads(block)["hooks"]["SessionStart"][0]["hooks"][0]["command"]
    args = shlex.split(command)
    assert len(args) == 3 and args[1] == "-ISB" and shlex.join(args) == command
    assert Path(args[0]).samefile(sys.executable), "Verify with the Python interpreter used for installation"
    assert Path(args[2]).name == "codex_vcc.py"
    release = Path(args[2]).parent
    files = release_files()
    assert release == HOME / "vcc" / release_name(files), "install this checkout before verifying"
    for folder in (release.parent, release, release / "vendor"):
        private_dir(folder, create=False)
    for name, data in files.items():
        path = release / name
        assert not path.is_symlink() and path.read_bytes() == data, "installed files differ"
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Fixture) as server:
        root = Path(tmp).resolve()
        home, work = root / "codex", root / "work"
        home.mkdir()
        work.mkdir()
        (home / "vcc").mkdir(mode=0o700)
        (home / "vcc" / release.name).symlink_to(release)
        (work / "fixture.log").write_text("FixtureBuildError: lane XJ-913\npassword=hidden-fixture\n"
                                          + "north " * 300 + "JuniperGate mark Q-731. " + "south " * 100
                                          + "JuniperGate due Tuesday. " + "west " * 100
                                          + "OtherGate due Friday. " + "south " * 800)
        source = home / "config.toml"
        key_path = json.dumps(str(CONFIG), ensure_ascii=False)[1:-1]
        source.write_text(f'''model_provider = "fixture"
developer_instructions = "Synthetic personalization remains intact."
model = "gpt-5.4"
model_auto_compact_token_limit = 50000
model_context_window = 150000
web_search = "disabled"
check_for_update_on_startup = false
[features]
token_budget = true
shell_snapshot = false
[analytics]
enabled = false
[model_providers.fixture]
name = "Fixture"
base_url = "http://127.0.0.1:{server.server_port}/v1"
wire_api = "responses"
requires_openai_auth = false
request_max_retries = 0
stream_max_retries = 0
[model_providers.fixture.capabilities]
remote_compaction = "v2"
''' + block.replace(key_path, json.dumps(str(source), ensure_ascii=False)[1:-1]), encoding="utf-8")
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with app_server(work, home) as app:
                hooks = reviewed(app.hooks(work), source, command)
                assert all(h["trustStatus"] == "trusted" for h in hooks)
                for auto in (False, True):
                    run_case(app, server, home, work, auto, release)
        finally:
            server.shutdown()


def preflight():
    """Run the full lifecycle with no installed hooks or user settings."""
    print("Testing installation and removal in a temporary Codex home only", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve() / "codex home"
        env = dict(HOME=tmp, CODEX_HOME=str(home), PATH=os.environ.get("PATH", os.defpath))
        for args in (["configure.py", "install"], ["verify.py"], ["configure.py", "remove"]):
            subprocess.run([sys.executable, "-B", *args], cwd=ROOT, env=env, check=True)
        if (home / "config.toml").read_bytes():
            raise RuntimeError("Removal left unexpected settings")
    print("Preflight passed in a temporary Codex home")


if __name__ == "__main__":
    if sys.argv[1:] == ["--preflight"]:
        preflight()
    elif len(sys.argv) == 1:
        verify()
    else:
        sys.exit("Use verify.py [--preflight]")
