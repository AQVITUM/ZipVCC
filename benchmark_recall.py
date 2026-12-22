"""Offline paired replay. Run python3 -B benchmark_recall.py /path/to/0.8-checkout.

Each question starts from the same confirmed compaction in its synthetic thread.
An excerpt must contain the actual answer, not just match the topic or row ID.
Distractors are excerpts without that marker. Redundant counts extra hits for
the same answer. Latency times the entire prompt hook after Python startup.
Token estimates round each injected message up to one token per four UTF-8 bytes.
No user sessions, model calls, tokenizer or network access required.
"""
import hashlib
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile
import time
from uuid import UUID
import zipfile


NAMES = """Merlin Kestrel Alpine Elm Quartz Delta Redwood Indigo Citrine Amber Aurora Pacific
           Willow Boreal Marble Juniper Tulip Falcon Halcyon Cedar Swift Cotton Atlas Linden""".split()


def fixture(n):
    a, b, c, d, e, f, g, h, missing = (NAMES[(n + i) % len(NAMES)] for i in range(9))
    version = f"{n // 8}.{n % 8 + 1}"
    commit = hashlib.sha256(f"change {n}".encode()).hexdigest()[:10]
    script = f"{b.lower()}-sync.py"
    flag = f"--{g.lower()}-mode"
    choose = random.Random(n).choice
    log = "unpacking project files\n" * 100
    rows = [
        ("exec", f"Installed version {version}.0 on node raven-42. Health check passed."),
        ("exec", f"Installed version {version}0.0 on node ibis-38 in staging."),
        ("exec", f"{script} failed at line 78 with orphaned lock."),
        ("exec", f"{script}.bak restored. No failure at line 22."),
        ("assistant", f"Commit {commit} fixes the invoice rounding bug."),
        ("assistant", f"Commit {commit[:-1]}f0 fixes the alternate date format."),
        ("user", f"Use the {c} queue for uploads to Paris."),
        ("user", f"Correction. Always route {c} uploads through Lisbon instead."),
        ("exec", f"{d} rollout failed. Aborted during schema migration."),
        ("exec", f"{d} rollout completed successfully on the green pool."),
        ("exec", log + f"{e} maps to service port 8426.\n" + log),
        ("assistant", f"Beim Projekt {f} lautet die Prüfsumme mondstein."),
        ("exec", f"To enable dry runs use mirror push {flag} preview."),
        ("user", f"Never enable telemetry in the {a} test environment."),
        ("exec", "Package recovery report\n" + log + "Recovered archive from north-vault.\n" + log),
        ("assistant", f"{h} snapshot expires on September 18."),
        ("exec", f"Probe for {h} beta passed on endpoint north-east."),
        ("exec", f"Probe for {h} beta passed on endpoint north-east. Retry 1."),
        ("exec", f"Probe for {h} beta passed on endpoint north-east. Retry 2."),
    ]
    for k in range(n % 6 + 1):
        project = NAMES[(n + 9 + k) % len(NAMES)]
        rows.append(("exec", f"Network update {k} finished. KNOWN_HEADERS\n"
                     f"Installed version 3.{k} on node {project}.\n" + log +
                     f"{project} rollout status. Archive migration report, endpoint failure and snapshot."))
        rows.append(("exec", f"{project.lower()}-sync.py failed. Retrying {project} uploads."))
    questions = [
        ("version", "raven-42", choose([f"Which node ran {version}?", f"Where was {version} installed?",
                                        f"Was version {version} healthy? Which node?", f"{version}?"])),
        ("filename", "orphaned lock", choose([f"Why did {script} fail?", f"Error in {script}?",
                                              f"What went wrong with {script}?"])),
        ("commit", "invoice rounding", choose([f"Explain {commit}", f"What did commit {commit} fix?"])),
        ("decision", "Lisbon", choose([f"Final destination for {c} uploads?", f"Where should {c} uploads go?"])),
        ("status", "green pool", choose([f"Did the latest {d} rollout succeed?", f"Current {d} rollout status?"])),
        ("rare", "8426", choose([f"Service port for {e}?", f"What port does {e} use?"])),
        ("german", "mondstein", choose([f"Prüfsumme für {f}?", f"Welche Prüfsumme hatte {f}?"])),
        ("command", "preview", choose([f"Dry run using {flag}?", f"Which value for {flag} enables dry runs?"])),
        ("constraint", "telemetry", choose([f"Forbidden in the {a} test environment?", f"Remind me of the {a} rule"])),
        ("buried", "north-vault", choose(["Where was the archive recovered from?", "Archive recovery source?"])),
        ("short", "September 18", f"{h} snapshot?"),
        ("duplicates", "north-east", choose([f"{h} beta endpoint?", f"Which endpoint passed the {h} probe?"])),
        ("absent", None, choose(["Who ordered the cafeteria supplies?", "Where is the meteorology exhibition?"])),
        ("collision", None, choose(["Work now?", "Any work?", "How does that work now?"])),
        ("unrelated", None, choose(["Draft a new holiday report", "Explain the solar system", "Plan a road trip"])),
        ("unknown", None, choose([f"Why did {missing.lower()}-sync.py fail?", f"Which node ran 8.{n}?"])),
        ("partial", None, choose([f"When was {d} founded?", f"Who designed the {e} logo?",
                                   f"Which county is {c} in?"])),
    ]
    return rows, questions


def replay(vcc, n, case):
    rows, questions = case
    rows = rows.copy()
    questions = questions.copy()
    sid = str(UUID(int=n + 1))
    path = vcc.HOME / "sessions" / f"rollout-{sid}.jsonl"
    path.parent.mkdir(exist_ok=True)

    def append(record, **payload):
        with path.open("a", encoding="utf-8") as out:
            print(json.dumps({"type": record, "payload": payload}), file=out)

    def hook(name, **fields):
        return vcc.handle(dict(session_id=sid, transcript_path=str(path), hook_event_name=name, **fields)) or {}

    append("session_meta", id=sid)
    append("event_msg", type="task_started", model_context_window=4096)
    # Fill the recent handoff so all answers require retrieval.
    rows.insert(0, ("user", "Review today's changes."))
    for i in range(100):
        rows.append(("user", f"Keep batch {i} separate."))
    for i in range(6):
        rows.extend([("assistant", f"Batch {i} finished. " * 10), ("exec", f"Step {i} finished. " * 10)])
    for i, (role, text) in enumerate(rows):
        if role == "exec":
            append("response_item", type="function_call", call_id=str(i), name="exec")
            append("response_item", type="function_call_output", call_id=str(i), output=text)
        else:
            kind = "UserMessage" if role == "user" else "AgentMessage"
            append("event_msg", type="item_completed",
                   item={"type": kind, "content": [{"type": "text", "text": text}]})
    hook("PreCompact", trigger="auto")
    append("compacted", message="", replacement_history=[])
    summary = hook("SessionStart", source="compact")["hookSpecificOutput"]["additionalContext"]
    append("response_item", type="message", role="developer", content=[{"text": summary}])
    hook("PostModelRequest")
    assert json.loads((vcc.HOME / "vcc/checks" / f"{sid}.json").read_bytes())["status"] == "delivered"
    archive = vcc.HOME / "vcc/archives" / f"{sid}.zip"
    assert archive.with_suffix(".sqlite").is_file()
    with zipfile.ZipFile(archive) as z:
        contents = [z.read(name).decode() for name in z.namelist()]
    random.Random(n).shuffle(questions)
    for group, answer, prompt in questions:
        if answer:
            assert answer not in summary and any(answer in row for row in contents), (group, answer)
        start = time.perf_counter_ns()
        result = hook("UserPromptSubmit", prompt=prompt)
        ms = (time.perf_counter_ns() - start) / 1e6
        assert "systemMessage" not in result, result
        text = result.get("hookSpecificOutput", {}).get("additionalContext", "")
        size = len(text.encode())
        hits = [json.loads(row)["text"] for row in text.splitlines()[1:]]
        assert size <= 1536 and len(hits) <= 3
        count = sum(answer is not None and answer in h for h in hits)
        yield dict(group=group, positive=int(bool(answer)), hit=int(count > 0),
                   first=int(bool(answer and hits and answer in hits[0])), snippets=len(hits),
                   distractors=len(hits) - count, redundant=max(0, count - 1),
                   false_positive=int(not answer and bool(hits)), guide_only=int(bool(text) and not hits),
                   silent_negative=int(not answer and not text), bytes=size, tokens_est=(size + 3) // 4, ms=ms)


def summarize(samples):
    totals = {k: sum(s[k] for s in samples) for k in samples[0] if k not in ("group", "ms")}
    times = sorted(s["ms"] for s in samples)
    return dict(n=len(samples), **totals, p50_ms=round(statistics.median(times), 3),
                p95_ms=round(times[(95 * len(times) - 1) // 100], 3))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--worker":
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from benchmark_cases import CASES
        sys.path[0] = sys.argv[2]
        with tempfile.TemporaryDirectory() as home:
            os.environ["CODEX_HOME"] = os.environ["HOME"] = home
            import codex_vcc
            assert Path(codex_vcc.__file__).resolve().parent == Path(sys.argv[2]).resolve()
            generated = [s for n in range(len(NAMES)) for s in replay(codex_vcc, n, fixture(n))]
            mixed = [s for n, case in enumerate(CASES, len(NAMES)) for s in replay(codex_vcc, n, case)]
        samples = generated + mixed
        groups = sorted({s["group"] for s in samples})
        report = {g: summarize([s for s in samples if s["group"] == g]) for g in groups}
        print(json.dumps(dict(version=codex_vcc.HEADER, total=summarize(samples),
                              generated=summarize(generated), mixed=summarize(mixed), groups=report)))
    elif len(sys.argv) == 2:
        reports = []
        for root in (Path(sys.argv[1]).resolve(), Path(__file__).resolve().parent):
            output = subprocess.check_output([sys.executable, "-ISB", __file__, "--worker", str(root)])
            reports.append(json.loads(output))
        print(json.dumps(reports, indent=2))
    else:
        sys.exit(__doc__)
