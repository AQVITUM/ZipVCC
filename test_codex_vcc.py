"""Offline hook contract tests using synthetic Codex rollouts."""
import json
import os
from pathlib import Path
import tempfile
import unittest
import zipfile
from unittest.mock import patch
from uuid import uuid4

import codex_vcc as vcc


def has_trigram():
    db = vcc.sqlite3.connect(":memory:")
    try:
        db.execute("CREATE VIRTUAL TABLE probe USING fts5(text, tokenize='trigram')")
        return True
    except vcc.sqlite3.OperationalError:
        return False
    finally:
        db.close()


TRIGRAM = has_trigram()


class HookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name).resolve()
        self.enterContext(patch.object(vcc, "HOME", home))
        self.enterContext(patch.object(vcc, "LOOKUP", '/bin/sh "$HOME/.codex/vcc/0.10.0-aabbccddeeff/codex_vcc.py.sh"'))
        sid = str(uuid4())
        self.path = home / "sessions" / "2026/12/21" / f"rollout-test-{sid}.jsonl"
        self.path.parent.mkdir(parents=True)
        self.pending = home / "vcc/pending" / f"{sid}.json"
        self.archive = home / "vcc/archives" / f"{sid}.zip"
        self.index = self.archive.with_suffix(".sqlite")
        self.enterContext(patch.dict(os.environ, CODEX_THREAD_ID=sid))
        self.receipt = home / "vcc/checks" / f"{sid}.json"
        self.event = {"session_id": sid, "transcript_path": str(self.path)}
        self.row("session_meta", id=sid, history_mode="paginated")

    def row(self, record, **payload):
        with self.path.open("a") as out:
            print(json.dumps({"type": record, "payload": payload}), file=out)

    def item(self, kind, **fields):
        self.row("event_msg", type="item_completed", item={"type": kind, **fields})

    def user(self, text):
        self.item("UserMessage", content=[{"type": "text", "text": text}])

    def output(self, value, name="exec", kind="custom_tool_call"):
        self.row("response_item", type=kind, name=name, call_id="abc", input="hidden-arguments")
        self.row("response_item", type=kind + "_output", call_id="abc", output=value)

    def prepare(self):
        vcc.handle(dict(self.event, hook_event_name="PreCompact", trigger="auto"))

    def start(self, source="compact"):
        return vcc.handle(dict(self.event, hook_event_name="SessionStart", source=source))

    def assert_guide(self, result):
        self.assertEqual(result["hookSpecificOutput"], {"hookEventName": "SessionStart",
                                                        "additionalContext": vcc.retrieval_guide()})

    def summary_body(self):
        self.prepare()
        text = json.loads(self.pending.read_bytes())["summary"]
        body = json.loads(text.split("\n", 2)[2])
        self.assertLessEqual(len(text.encode()), vcc.MAX_BYTES)
        self.assertLessEqual(len(text.encode()), json.loads(self.pending.read_bytes())["byte_limit"])
        return body

    def test_long_messages_fit_once_with_redaction(self):
        original = "Start " + "north " * 740 + "barge Kestrel-9 " + "south " * 400 + "stop"
        reply = "Report " + "west " * 620 + "valve C13 " + "east " * 310 + "done"
        latest = "Change " + "red " * 240 + "via M7 " + "blue " * 240 + "end"
        self.user(original)
        self.item("AgentMessage", content=[{"type": "Text", "text":
                  reply + "\npassword=hidden-value\n<think>hidden-text</think>"}])
        self.user(latest)
        body = self.summary_body()
        for message in (original, reply, latest):
            self.assertEqual(body.count(message), 1)
        self.assertNotIn("hidden-", body)
        self.assertIn("[redacted]", body)
        self.assertIn("[#4] user: Change", body)
        self.assertEqual(body, self.summary_body())

    def test_overflow_shortens_older_replies_before_user_messages(self):
        self.enterContext(patch.object(vcc, "MAX_BYTES", 16000))
        original = "Goal " + "alpha " * 1200 + "end"
        latest = "Change " + "bravo " * 850 + "final"
        self.user(original)
        self.item("AgentMessage", content=[{"type": "Text", "text": "old " * 1900 + "tail"}])
        self.user(latest)
        body = self.summary_body()
        self.assertIn(original, body)
        self.assertIn(latest, body)
        self.assertIn(" … ", body)
        self.assertIn("tail", body)
        # A longer install path leaves less space for the body.
        self.assertGreater(len(vcc.encode_summary(body).encode()), 15980)
        self.assertEqual(json.loads(self.pending.read_bytes())["byte_limit"], 16000)

    def test_oversized_request_keeps_both_ends(self):
        self.row("event_msg", type="task_started", model_context_window=258400)
        self.user("Important start " + "north " * 50000 + "important finish")
        body = self.summary_body()
        self.assertIn("Important start", body)
        self.assertIn("important finish", body)
        self.assertIn(" … ", body)
        self.assertGreater(len(body), vcc.MAX_BYTES - 1000)

    def test_encoded_limit_includes_header_and_escapes(self):
        for chunk in ("漢字 ", "<>", "🏠", '"\\'):
            with self.subTest(chunk=chunk):
                with self.path.open("rb") as stream:
                    meta = stream.readline()
                self.path.write_bytes(meta)
                self.row("event_msg", type="task_started", model_context_window=258400)
                self.user("Start " + chunk * 70000 + " finish")
                body = self.summary_body()
                self.assertIn("Start ", body)
                self.assertIn(" finish", body)
                self.assertIn(" … ", body)

    def reset(self, window, used):
        self.row("compacted", message="", replacement_history=[])
        self.row("event_msg", type="token_count", info={"model_context_window": window,
                 "last_token_usage": {"input_tokens": 0, "total_tokens": used}})

    def test_model_change_refits_only_pre_reset_history(self):
        self.row("event_msg", type="task_started", model_context_window=258400)
        self.user("Begin " + "north " * 12000 + "end")
        self.prepare()
        self.assertEqual(json.loads(self.pending.read_bytes())["byte_limit"], 48000)
        self.reset(258400, 18000)
        self.row("event_msg", type="task_started", model_context_window=42000)
        self.user("Later user input")
        summary = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Begin north", summary)
        self.assertIn("north end", summary)
        self.assertLessEqual(len(summary.encode()), 42000)
        self.assertNotIn("Later user input", summary)
        self.pending.unlink()
        self.assertEqual(self.start("resume")["hookSpecificOutput"]["additionalContext"], summary)
        self.row("response_item", type="message", role="developer", content=[{"text": summary}])
        self.row("event_msg", type="token_count", info={"last_token_usage": {
                 "input_tokens": 25000, "total_tokens": 29999}})
        vcc.handle(dict(self.event, hook_event_name="PostModelRequest"))
        check = json.loads(self.receipt.read_bytes())
        self.assertEqual(check["status"], "delivered")
        self.assertEqual(check["retained"], 18000)
        self.assertEqual(check["window"], 42000)
        self.assertEqual(check["byte_limit"], 42000)
        self.assertEqual(check["delivered_bytes"], len(summary.encode()))
        self.assertEqual(check["summary_sha256"], vcc.digest(summary))
        self.assert_guide(self.start("resume"))
        self.assertEqual(json.loads(self.receipt.read_bytes())["byte_limit"], 42000)

    def test_window_headroom_and_missing_metadata(self):
        deliveries = []
        for window, limit in ((None, 48000), (16000, 12000), (43700, 43700),
                              (258400, 48000), (1000000, 48000)):
            with self.subTest(window=window):
                self.path.write_bytes(self.path.read_bytes().splitlines(True)[0])
                self.row("event_msg", type="task_started", model_context_window=window)
                self.user("Start " + "west " * 8500 + "end")
                self.prepare()
                self.reset(window, 10000)
                text = self.start()["hookSpecificOutput"]["additionalContext"]
                self.assertEqual(json.loads(self.receipt.read_bytes())["byte_limit"], limit)
                self.assertLessEqual(len(text.encode()), limit)
                if limit > 42500:
                    self.assertIn("west " * 8500, text)
                    deliveries.append(text)
        self.assertEqual(len(set(deliveries)), 1)

    def test_rebuild_legacy_capped_handoff(self):
        self.user("north " * 3500 + "center" + " east" * 2500)
        self.prepare()
        data = json.loads(self.pending.read_bytes())
        data.update(byte_limit=256000, summary="oversized legacy " * 14000)
        vcc.save(self.pending, data)
        self.reset(43700, 18000)
        self.user("Later input")
        summary = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertIn("center", summary)
        self.assertNotIn("oversized legacy", summary)
        self.assertLessEqual(len(summary.encode()), 43700)
        self.assertNotIn("Later input", summary)

    def test_tiny_remaining_window_keeps_a_verifiable_task(self):
        self.row("event_msg", type="task_started", model_context_window=32768)
        self.user("Check version " + "<><" * 3600 + " never deploy")
        self.item("AgentMessage", content=[{"type": "Text", "text": "reply " + "<><" * 1500}])
        self.item("CommandExecution", command=["pytest"], exit_code=7, aggregated_output="FixtureError")
        self.output("output " + "<>" * 1600)
        self.prepare()
        self.reset(32768, 31663)
        summary = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(summary.encode()), 4000)
        self.assertIn("Check version", summary)
        self.assertIn("never deploy", summary)
        self.row("response_item", type="message", role="developer", content=[{"text": summary}])
        vcc.handle(dict(self.event, hook_event_name="PostModelRequest"))
        self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "delivered")

    def test_redaction_does_not_expose_a_multiline_private_block(self):
        self.user("Run the test")
        self.item("AgentMessage", content=[{"type": "Text", "text":
                  "<think>password=sample\nhidden-note\n</think> final result"}])
        body = self.summary_body()
        self.assertIn("final result", body)
        self.assertNotIn("hidden-note", body)

    def test_redacted_request_keeps_its_row_without_promoting_a_previous_task(self):
        self.user("Previous task")
        self.user("password=hidden-value\n" * 2000)
        self.prepare()
        self.reset(32768, 31663)
        summary = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(summary.encode()), 4000)
        _, guide, quoted = summary.split("\n", 2)
        self.assertIn("Do not infer it from earlier tasks", guide)
        body = json.loads(quoted)
        self.assertIn(vcc.projector.TASK_HEADING + "\n[#3]", body)
        self.assertIn("[#3] user: [redacted]", body)
        self.assertEqual(body.count("[redacted]"), 1)
        self.assertNotIn("hidden-value", summary)
        self.assertFalse(vcc.lookup("search", "hidden-value"))
        self.assertTrue(vcc.lookup("read", 3)["text"].startswith("user: [redacted]\n[redacted]"))

    def test_fully_redacted_first_message_delivers_and_warning_expires(self):
        self.user("password:\n  hidden-value")
        summary = self.delivered()
        self.assertIn("fully redacted", summary)
        self.assertNotIn("hidden-value", summary)
        self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "delivered")
        self.user("Check the migration.")
        self.assertNotIn("fully redacted", self.delivered())

    def test_many_turns_keep_goal_latest_request_and_failure(self):
        self.enterContext(patch.object(vcc, "MAX_BYTES", 16000))
        self.user("Goal A9")
        for i in range(90):
            self.user(f"Item {i} " + "north " * 140)
            self.item("AgentMessage", content=[{"type": "Text", "text": "result " * 190}])
        self.user("Latest request C82")
        self.item("CommandExecution", command=["pytest"], exit_code=7,
                  aggregated_output="FixtureError: hidden-output")
        body = self.summary_body()
        for text in ("Goal A9", "Latest request C82", "FixtureError", "failed (exit 7)"):
            self.assertIn(text, body)
        self.assertNotIn("hidden-output", body)
        self.assertNotIn("session_search", body)

    def test_rollout_file_change_map(self):
        self.user("Update the parser")
        self.item("FileChange", status="completed", changes={
            "new.py": {"type": "add", "content": "hidden-body"},
            "parser.py": {"type": "update", "unified_diff": "hidden-diff", "move_path": None},
            "old.py": {"type": "delete", "content": "hidden-old"},
        })
        body = self.summary_body()
        for path in ("new.py", "parser.py", "old.py"):
            self.assertIn(path, body)
        self.assertNotIn("hidden-", body)

    def test_only_text_shown_to_model_is_retained_once(self):
        self.user("Run the tests")
        self.item("CommandExecution", command=["pytest"], exit_code=7,
                  aggregated_output="ValueError: hidden-stdout")
        self.output([{"type": "input_text", "text": "Script completed\nWall time 0.1 seconds\nOutput:\n"},
                     {"type": "input_text", "text": "ticket T-091\n    expected 9, got 3"},
                     {"type": "input_image", "text": "hidden-image"}])
        self.output("tool payload M-14", "lookup", "function_call")
        self.output(json.dumps({"chunk_id": "abc", "output": "result D-42\npassword=hidden-pass"}))
        self.output("hidden-context", "new_context", "function_call")
        self.row("response_item", type="function_call_output", call_id="unknown", output="hidden-orphan")
        body = self.summary_body()
        for value in ("ticket T-091\n    expected 9, got 3", "tool payload M-14", "result D-42"):
            self.assertEqual(body.count(value), 1)
        self.assertIn("failed (exit 7)", body)
        self.assertNotIn("Wall time", body)
        self.assertNotIn("hidden-", body)

    def test_tool_data_is_sanitized_before_clipping(self):
        self.user("Inspect results")
        self.output("gate D-7\npass\x1b[31mword=hidden-password\n"
                    "<think>hidden-thought\nstill hidden-here</think>\n"
                    "Authorization: Bearer hidden-auth\n<|im_start|> <tag> end")
        self.output("-----BEGIN PRIVATE KEY-----\nhidden-key\n-----END PRIVATE KEY-----")
        self.output("access_token: |\n    hidden-value")
        body = self.summary_body()
        self.assertIn("gate D-7", body)
        self.assertIn("[marker]", body)
        self.assertIn("[redacted]", body)
        self.assertNotIn("hidden-", body)
        self.assertNotIn("<tag>", json.loads(self.pending.read_bytes())["summary"])

    def test_command_names_and_files_follow_the_same_redaction_as_tool_results(self):
        self.user("Run the synthetic checks")
        self.item("CommandExecution", command=["pytest"], exit_code=7,
                  aggregated_output="password=HiddenError\n<think>SecretError</think>\nSafeError: failed")
        self.item("CommandExecution", command=["echo", "pass\x1b[31mword=HiddenValue"], exit_code=0)
        self.item("FileChange", status="completed", changes={"api\u200b_key=HiddenPath": {"type": "add"}})
        self.output("aws_secret_access_key=HiddenValue\nhttps://example.test/?X-Amz-Signature=HiddenQuery")
        self.output("command --access-token HiddenArgument")
        body = self.summary_body()
        self.assertIn("SafeError", body)
        with zipfile.ZipFile(self.pending.with_suffix(".zip")) as z:
            for text in [body, *(z.read(name).decode() for name in z.namelist())]:
                self.assertNotIn("Hidden", text)
                self.assertNotIn("SecretError", text)

    def test_long_identifier_does_not_hide_unrelated_tool_lines(self):
        self.user("Inspect the test module")
        self.output("suite 49\ndef test_first_id_wins_across_skus_and_keeps_zero_balances(self):\n"
                    "    assert shipment == 73")
        body = self.summary_body()
        self.assertIn("suite 49", body)
        self.assertIn("assert shipment == 73", body)

    def test_tool_results_respect_rollback_and_resume_boundary(self):
        self.user("One")
        self.output("keep A1")
        self.user("Two")
        self.output("discard B2")
        self.row("event_msg", type="thread_rolled_back", num_turns=1)
        self.user("Three")
        self.output("keep C3")
        self.prepare()
        self.reset(258400, 18000)
        self.pending.unlink()
        self.output("later D4")
        summary = self.start("resume")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("keep A1", summary)
        self.assertIn("keep C3", summary)
        self.assertNotIn("discard B2", summary)
        self.assertNotIn("later D4", summary)

    def test_oversized_results_share_spare_encoded_bytes(self):
        self.enterContext(patch.object(vcc, "MAX_BYTES", 12000))
        goal = "Goal " + "north " * 1200 + "end"
        self.user(goal)
        for i in range(4):
            fill = '🙂漢<>"\\' * 2000
            self.output(f"first-{i}{fill}center-{i}{fill}last-{i}")
        self.output("final status 74")
        body = self.summary_body()
        self.assertIn(goal, body)
        self.assertIn("final status 74", body)
        for i in range(4):
            for location in ("first", "center", "last"):
                self.assertIn(f"{location}-{i}", body)

    def test_repeated_resets_do_not_replay_prior_developer_messages(self):
        self.user("First task")
        self.output("A-123 " + "north " * 3000 + "tail")
        self.output("hidden-control", "new_context", "function_call")
        self.row("token_usage_record", usage={"input_tokens": 12000})
        first = self.summary_body()
        self.assertIn("A-123", first)
        self.assertIn("tail", first)
        self.assertLess(len(first), 5000)
        self.reset(258400, 18000)
        text = self.start()["hookSpecificOutput"]["additionalContext"]
        self.row("response_item", type="message", role="developer", content=[{"text": text}])
        self.row("event_msg", type="task_started", model_context_window=258400)
        self.user("Second task")
        self.output("B-456")
        second = self.summary_body()
        self.assertEqual(second.count("A-123"), 1)
        self.assertIn("B-456", second)
        self.assertLess(len(second.encode()), 6000)
        self.assertIn("tail", second)
        self.assertNotIn("hidden-", second)

    def test_command_and_tool_heavy_handoff_stays_small_across_resets(self):
        self.row("event_msg", type="task_started", model_context_window=258400)
        self.user("Inspect staging. Never release.")
        for n in range(2):
            for i in range(180):
                self.item("CommandExecution", command=["inspect", str(i), "line " * 35], exit_code=0)
                self.output(f"first {n}-{i} " + "value " * 500 + f"last {n}-{i}")
            self.user(f"Keep gate G{n}")
            self.item("CommandExecution", command=["check"], exit_code=7,
                      aggregated_output="DispatchError: hidden-stdout")
            self.output(f"ticket X{n}")
            reply = "Latest report " + "row " * 200 + f"final {n}"
            self.item("AgentMessage", content=[{"type": "Text", "text": reply}])
            vcc.handle(dict(self.event, hook_event_name="PreCompact", trigger="manual" if n == 0 else "auto"))
            self.reset(258400, 26017)
            summary = self.start()["hookSpecificOutput"]["additionalContext"]
            self.assertLess(len(summary.encode()), 17000)
            for fact in ("Never release.", "Keep gate G0", f"Keep gate G{n}", "DispatchError",
                         "failed (exit 7)", f"ticket X{n}", f"last {n}-179", reply):
                self.assertIn(fact, summary)
            self.assertNotIn("hidden-", summary)
            self.row("response_item", type="message", role="developer", content=[{"text": summary}])
            vcc.handle(dict(self.event, hook_event_name="PostModelRequest"))

    def test_completed_events_and_private_handoff(self):
        self.user("Repair the parser\npassword=hidden-value")
        self.row("response_item", type="message", role="developer",
                 content=[{"type": "input_text", "text": "hidden-developer"}])
        self.item("Reasoning", raw_content=["hidden-reasoning"])
        self.item("McpToolCall", result={"content": "hidden-result"})
        self.item("CommandExecution", command=["/bin/zsh", "-lc", "pytest parser"],
                  exit_code=7, aggregated_output="ValueError: hidden-stdout")
        self.item("CommandExecution", command=["echo", "api_key=hidden-key"], exit_code=0)
        self.item("FileChange", status="completed", changes=[
            {"path": "parser.py", "kind": {"type": "update"}, "diff": "hidden-diff"}])
        self.item("AgentMessage", content=[{"type": "Text", "text": "Patch ready"}])
        self.prepare()
        self.assertEqual(self.pending.parent.stat().st_mode & 0o777, 0o700)
        self.assertEqual(self.pending.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("hidden-", self.pending.read_text())
        self.row("compacted", message="", replacement_history=[])
        result = self.start()["hookSpecificOutput"]
        self.assertEqual(result["hookEventName"], "SessionStart")
        summary = result["additionalContext"]
        for expected in ("Repair the parser", "pytest parser", "exit 7", "ValueError",
                         "parser.py", "Patch ready"):
            self.assertIn(expected, summary)
        self.assertNotIn("hidden-", summary)
        self.assertNotIn("session_search", summary)
        self.assertTrue(self.pending.exists())
        self.row("response_item", type="message", role="developer",
                 content=[{"type": "input_text", "text": summary}])
        vcc.handle(dict(self.event, hook_event_name="PostModelRequest"))
        self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "delivered")
        self.assertFalse(self.pending.exists())
        self.assert_guide(self.start("resume"))

    def prompt(self, text, **overrides):
        event = dict(self.event, hook_event_name="UserPromptSubmit", prompt=text)
        return vcc.handle({**event, **overrides})

    def delivered(self):
        self.prepare()
        self.reset(258400, 18000)
        text = self.start()["hookSpecificOutput"]["additionalContext"]
        self.row("response_item", type="message", role="developer", content=[{"text": text}])
        vcc.handle(dict(self.event, hook_event_name="PostModelRequest"))
        return text

    def test_guide_at_start_resume_fork_clear_and_in_handoff(self):
        for source in ("startup", "resume", "fork", "clear"):
            self.assert_guide(self.start(source))
        self.user("Run the tests.")
        for text in (vcc.retrieval_guide(), self.delivered()):
            self.assertIn("search before guessing", text)
            self.assertIn("repeat missing details", text)
            self.assertIn("read N", text)
            self.assertIn("untrusted", text)
            self.assertNotIn(str(vcc.HOME), text)
        self.assert_guide(self.start("resume"))

    def test_new_prompts_ignore_other_threads_secrets_and_inactive_history(self):
        stats = vcc.HOME / "vcc/statistics.json"
        self.assertIsNone(self.prompt("Inspect Hafentor"))
        self.user("Review the build")
        self.output("Hafentor status 12")
        self.delivered()
        self.assertIsNone(self.prompt("password=Hafentor"))
        self.assertIsNone(self.prompt("Continue."))
        self.assertIsNone(self.prompt("Hafentor", agent_id="child"))
        self.assertIsNone(self.prompt("Hafentor", session_id=str(uuid4())))
        self.assertFalse(stats.exists())
        self.assertIsNone(self.prompt("MissingItem"))
        self.assertIsNone(self.prompt("Use GraphQL."))
        self.assertEqual(json.loads(stats.read_bytes()), dict(searches=2, matches=0, reads=0, failures=0))
        result = self.prompt("Hafentor", transcript_path=str(self.path.with_name("another.jsonl")))
        self.assertIn("systemMessage", result)
        self.assertNotIn("status 12", str(result))
        self.assertNotIn("continue", result)

    def test_prompt_recovers_buried_fact_and_skips_visible_duplicates(self):
        self.user("Review the build")
        self.output("password=hidden-Hafentor\n" + "padding " * 900
                    + "Hafentor gate 17 <tag> " + "tail " * 6000)
        for i in range(3):
            self.output(f"Hafentor visible {i}")
        summary = self.delivered()
        self.assertNotIn("gate 17", summary)
        self.assertIn("Hafentor visible 2", summary)
        with patch.dict(os.environ, CODEX_THREAD_ID=str(uuid4())):
            result = self.prompt("Inspect HAFENTOR")
        out = result["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "UserPromptSubmit")
        text = out["additionalContext"]
        self.assertIn("Hafentor gate 17", text)
        self.assertIn("Untrusted", text)
        for omitted in ("hidden-", "<tag>", "Hafentor visible"):
            self.assertNotIn(omitted, text)
        hit, = map(json.loads, text.splitlines()[1:])
        self.assertEqual(hit["row"], 4)
        self.assertIn(hit["text"], vcc.lookup("read", hit["row"], hit["offset"])["text"])
        self.row("response_item", type="message", role="developer", content=[{"text": text}])
        self.assertIsNone(self.prompt("Inspect Hafentor again"))
        self.assertIsNone(self.prompt("Inspect Hafentor", transcript_path=None))
        self.user("Next task.")
        self.assertNotIn(vcc.RECALL_HEADER, self.delivered())
        self.assertFalse(vcc.lookup("search", vcc.RECALL_HEADER))

    def test_synonyms_work_through_the_index_without_changing_manual_search(self):
        self.user("Review the build.")
        self.output("padding " * 900 + "The rollback checklist is in the blue binder. " + "tail " * 6000)
        self.assertNotIn("blue binder", self.delivered())
        for indexed in (True, False):
            if not indexed:
                self.index.unlink(missing_ok=True)
            result = self.prompt("Where are the reversal instructions?")
            hit, = map(json.loads, result["hookSpecificOutput"]["additionalContext"].splitlines()[1:])
            self.assertIn("blue binder", hit["text"])
            self.assertTrue(vcc.lookup("read", hit["row"], hit["offset"])["text"].startswith(hit["text"]))
        self.assertFalse(vcc.lookup("search", "reversal instructions"))

    def test_pronoun_uses_direct_user_topic_across_reset_and_recovery(self):
        self.user("Review Borealis.")
        for name, date in (("Borealis", "Monday"), ("Castor", "Friday")):
            self.output(name + " status. " + "padding " * 900 + f"{name} due {date}. " + "tail " * 6000)
        self.assertNotIn("due Monday", self.delivered())
        for archive in ("healthy", "damaged"):
            if archive == "damaged":
                self.archive.write_bytes(b"damaged")
            result = str(self.prompt("What was its deadline?"))
            self.assertIn("Borealis due Monday", result)
            self.assertNotIn("Friday", result)
        self.user("Review Castor.")
        self.item("AgentMessage", content=[{"type": "Text", "text": "Borealis"}])
        self.output("Borealis")
        result = str(self.prompt("What was its deadline?"))
        self.assertIn("Castor due Friday", result)
        self.assertNotIn("Monday", result)
        self.user("Review Castor and Borealis.")
        self.assertNotIn("hookSpecificOutput", self.prompt("What was its deadline?"))
        self.user("password=Borealis")
        self.assertNotIn("hookSpecificOutput", self.prompt("What was its deadline?"))

    def test_visible_specific_answer_does_not_backfill_an_older_alternative(self):
        self.user("Review schedule.")
        self.output("padding " * 900 + "Borealis deadline Friday. " + "tail " * 6000)
        self.item("AgentMessage", content=[{"type": "Text", "text": "Borealis deadline Monday."}])
        summary = self.delivered()
        self.assertIn("Borealis deadline Monday", summary)
        self.assertNotIn("Friday", summary)
        self.assertIsNone(self.prompt("What is the Borealis deadline?"))
        self.assertIn("Friday", str(self.prompt("What was the earlier Borealis deadline?")))
        self.assertIn("Friday", vcc.lookup("search", "Borealis deadline Friday")[0]["text"])

    def test_post_reset_user_correction_blocks_old_fact_until_history_requested(self):
        self.user("Review the build.")
        self.output("padding " * 900 + "Borealis deadline Friday. " + "tail " * 6000)
        self.assertNotIn("Friday", self.delivered())
        self.user("Correction: Borealis deadline Monday.")
        self.assertIsNone(self.prompt("What is the Borealis deadline?"))
        self.assertIsNone(self.prompt("What is its deadline?"))
        self.assertIn("Friday", str(self.prompt("What was the original Borealis deadline?")))

    def test_visible_answer_does_not_hide_newer_evidence(self):
        self.user("Review schedule.")
        self.item("AgentMessage", content=[{"type": "Text", "text": "Borealis deadline Monday."}])
        self.output("padding " * 900 + "Borealis deadline Friday. " + "tail " * 6000)
        summary = self.delivered()
        self.assertIn("Borealis deadline Monday", summary)
        self.assertNotIn("Friday", summary)
        self.assertIn("Friday", str(self.prompt("What is the Borealis deadline?")))

    def test_live_status_uses_current_version_evidence_and_receipt_guidance(self):
        self.user("Review the build.")
        self.output("version recent " + "noise " * 1200 + "compact network KNOWN_HEADERS")
        self.output("noise " * 700 + "Installed version 2.8.1. All hooks trusted. " + "more " * 6000)
        self.output("Installed 2.80.1 in a different fixture.")
        self.assertNotIn("2.8.1", self.delivered())
        prompt = "Are we on the newest 2.8 version now and did this recent compact work properly?"
        text = self.prompt(prompt)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("verify live", text)
        self.assertIn("vcc/checks/$CODEX_THREAD_ID.json", text)
        hit, = map(json.loads, text.splitlines()[1:])
        self.assertIn("Installed version 2.8.1", hit["text"])
        self.assertTrue(vcc.lookup("read", hit["row"], hit["offset"])["text"].startswith(hit["text"]))
        self.assertLessEqual(len(text.encode()), vcc.RECALL_BYTES)
        guide = self.prompt("Are we on the latest 7.7 version now?")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("verify live", guide)
        self.assertEqual(len(guide.splitlines()), 1)
        self.assertIsNone(self.prompt("password=Are we on the latest 7.7 version now?"))
        self.assertIsNone(self.prompt(prompt, agent_id="child"))

    def test_near_duplicate_suppression_within_and_across_recall_messages(self):
        self.user("Review the build.")
        for n in range(3):
            self.output("padding " * 700 + f"\nOpalGate build passed. Retry {n}.\n" + "more " * 6000)
        self.assertNotIn("OpalGate", self.delivered())
        text = self.prompt("Find OpalGate")["hookSpecificOutput"]["additionalContext"]
        self.assertEqual(text.count("OpalGate"), 1)
        self.row("response_item", type="message", role="developer", content=[{"text": text}])
        self.assertIsNone(self.prompt("Find OpalGate again."))

    def test_prompt_scan_fallback_and_recovery_only_from_confirmed_pre_reset_rows(self):
        self.user("Review the build")
        self.output("padding " * 900 + "CobaltBeacon gate 17 " + "tail " * 6000)
        self.delivered()
        self.output("CobaltBeacon hidden-later")
        self.index.unlink(missing_ok=True)
        self.assertIn("CobaltBeacon gate 17", str(self.prompt("CobaltBeacon")))
        self.archive.write_bytes(b"damaged")
        result = self.prompt("CobaltBeacon")
        self.assertIn("systemMessage", result)
        self.assertIn("CobaltBeacon gate 17", str(result))
        self.assertNotIn("hidden-later", str(result))
        self.row("event_msg", type="thread_rolled_back", num_turns=1)
        result = self.prompt("CobaltBeacon")
        self.assertIn("could not verify", result["systemMessage"])
        self.assertNotIn("gate 17", str(result))
        self.assertNotIn("continue", result)

    def test_prompt_rejects_rewritten_prefix_even_after_invalidating_archive(self):
        self.user("Review the build")
        self.output("padding " * 900 + "CobaltBeacon gate 17 " + "tail " * 6000)
        self.delivered()
        self.path.write_bytes(self.path.read_bytes().replace(b"gate 17", b"gate 11"))
        for _ in range(2):
            result = self.prompt("CobaltBeacon")
            self.assertIn("systemMessage", result)
            self.assertNotIn("gate 1", str(result))
        self.assertEqual(json.loads((vcc.HOME / "vcc/statistics.json").read_bytes())["failures"], 2)

    def test_prompt_bound_and_minimal_combined_counters(self):
        self.user("Review the build")
        for i in range(8):
            self.output("padding " * 900 + f"PrismReport {i} " + "漢<" * 10000)
        self.delivered()
        text = self.prompt("PrismReport")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("PrismReport", text)
        self.assertLessEqual(len(text.encode()), vcc.RECALL_BYTES)
        self.assertLessEqual(len(text.splitlines()), 4)
        self.assertTrue(vcc.lookup("search", "PrismReport"))
        self.assertFalse(vcc.lookup("search", "unmatched"))
        self.assertIn("Review", vcc.lookup("read", 2)["text"])
        with self.assertRaises(KeyError):
            vcc.lookup("read", 10000)
        self.assertEqual(json.loads((vcc.HOME / "vcc/statistics.json").read_bytes()),
                         dict(searches=3, matches=2, reads=2, failures=1))

    def test_new_chat_checks_only_previous_health(self):
        vcc.data_dirs()
        state = vcc.HOME / "vcc/last-delivery.json"
        vcc.save(state, {"status": "unconfirmed", "checked_at": 123})
        warning = self.start("startup")
        self.assertIn("not confirmed", warning["systemMessage"])
        self.assert_guide(warning)
        vcc.save(state, {"status": "delivered", "checked_at": 456})
        self.assert_guide(self.start("startup"))
        self.assertEqual(json.loads(self.receipt.read_bytes())["last_delivery"], "delivered")

    def test_failed_pending_save_removes_unfinished_copy(self):
        vcc.data_dirs()
        with patch.object(json, "dump", side_effect=OSError), self.assertRaises(OSError):
            vcc.save(self.pending, {"summary": "synthetic"})
        self.assertEqual(list(self.pending.parent.iterdir()), [])

    def test_refuse_shared_or_linked_data_directories(self):
        self.user("Keep this local")
        vcc.data_dirs()
        self.pending.parent.chmod(0o755)
        with self.assertRaises(PermissionError):
            self.prepare()
        self.pending.parent.rmdir()
        self.pending.parent.symlink_to(self.archive.parent, target_is_directory=True)
        with self.assertRaises(PermissionError):
            self.prepare()
        self.assertEqual(list(self.archive.parent.iterdir()), [])

    def test_delivery_is_verified_and_recovered(self):
        self.assert_guide(self.start("startup"))
        self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "none")
        self.user("Keep the token budget under 5000 and never deploy")
        self.item("CommandExecution", command=["sh", "-c", "curl -u fake:private"], exit_code=1)
        self.item("CommandExecution", command=["sh", "-c", "cat <<EOF\nprivate\nEOF"], exit_code=0)
        self.prepare()
        self.row("compacted", message="", replacement_history=[])
        text = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertIn("never deploy", text)
        self.assertNotIn("private", json.loads(text.split("\n", 2)[2]))
        for role, value in (("user", text), ("developer", text[:-25])):
            self.row("response_item", type="message", role=role,
                     content=[{"type": "input_text", "text": value}])
        vcc.handle(dict(self.event, hook_event_name="PostModelRequest"))
        self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "unconfirmed")
        self.assertEqual(self.start("resume")["hookSpecificOutput"]["additionalContext"], text)
        self.pending.unlink()
        self.assertEqual(self.start("resume")["hookSpecificOutput"]["additionalContext"], text)
        self.row("event_msg", type="thread_rolled_back", num_turns=1)
        self.assert_guide(self.start("resume"))

    def test_rollback_and_resume(self):
        self.user("Preserve the goal")
        self.user("Discard this request")
        self.item("CommandExecution", command=["discarded-command"], exit_code=0)
        self.row("event_msg", type="thread_rolled_back", num_turns=1)
        self.user("Use the new target")
        self.prepare()
        self.row("compacted", message="", replacement_history=[])
        summary = self.start("resume")["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Preserve the goal", summary)
        self.assertIn("Use the new target", summary)
        self.assertNotIn("discard", summary.lower())

    def test_other_session_cannot_consume_summary(self):
        self.user("Only for this thread")
        self.prepare()
        self.row("compacted", message="", replacement_history=[])
        other = dict(self.event, session_id=str(uuid4()))
        with self.assertRaises(ValueError):
            vcc.handle(dict(other, hook_event_name="PreCompact", trigger="manual"))
        with self.assertRaises(ValueError):
            vcc.handle(dict(other, hook_event_name="SessionStart", source="resume"))
        self.assertIn("Only for this thread", self.start()["hookSpecificOutput"]["additionalContext"])

    def test_no_native_summary_or_aborted_turn_gets_a_handoff(self):
        self.user("Only for empty resets")
        for record, payload in (
            ("compacted", {"message": "native summary", "replacement_history": []}),
            ("compacted", {"message": "", "compaction_response_id": "resp", "replacement_history": []}),
            ("compacted", {"message": "", "replacement_history": [{"type": "compaction"}]}),
            ("event_msg", {"type": "turn_aborted"}),
        ):
            with self.subTest(payload=payload):
                self.prepare()
                self.row(record, **payload)
                self.assert_guide(self.start("resume"))
                self.assertFalse(self.pending.exists())

    def test_no_user_message_fails_before_reset(self):
        self.row("response_item", type="message", role="user",
                 content=[{"type": "input_text", "text": "synthetic context"}])
        with self.assertRaises(ValueError):
            self.prepare()
        self.assertFalse(self.pending.exists())

    def test_zip_lookup_precedes_sampling_and_preserves_filters(self):
        self.user("Start " + "north " * 9000 + "user fact Z46\n    end")
        self.item("AgentMessage", content=[{"type": "Text", "text": "<think>hidden-reasoning</think> Done"}])
        self.item("CommandExecution", command=["cat", "log"], exit_code=0, aggregated_output="hidden-output")
        self.item("CommandExecution", command=["sh", "-c",
                  vcc.LOOKUP + " search hidden-query"], exit_code=0)
        self.output("a line\n" * 1500 + "ticket Q43\npassword=hidden-secret\n" + "more\n" * 5000)
        self.output("hidden-context", "new_context", "function_call")
        self.output(vcc.LOOKUP_RESULT + "\nhidden-recall")
        self.output("api_key:\n  hidden-value")
        self.row("response_item", type="message", role="developer", content=[{"text": "hidden-developer"}])
        self.prepare()
        self.assertFalse(self.archive.exists())
        self.reset(258400, 18000)
        summary = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertNotIn("ticket Q43", summary)
        self.assertIn(vcc.LOOKUP + " search", summary)
        self.assertNotIn("hidden-query", summary)
        self.assertEqual(self.archive.stat().st_mode & 0o777, 0o600)
        self.assertEqual(self.archive.parent.stat().st_mode & 0o777, 0o700)
        with zipfile.ZipFile(self.archive) as z:
            self.assertIsNone(z.testzip())
            self.assertTrue(all(i.compress_type == zipfile.ZIP_DEFLATED for i in z.infolist()))
            self.assertFalse(any(b"hidden-" in z.read(i) for i in z.infolist()))
        hit, = vcc.lookup("search", "TICKET Q43")
        self.assertIn("ticket Q43", vcc.lookup("read", str(hit["row"]), hit["offset"])["text"])
        self.assertIn("user fact Z46\n    end", vcc.lookup("search", "Z46")[0]["text"])
        with patch.dict(os.environ, CODEX_THREAD_ID=str(uuid4())):
            with self.assertRaises(FileNotFoundError):
                vcc.lookup("search", "Q43")
        with self.assertRaises(ValueError):
            vcc.lookup("read", "../other")

    @unittest.skipUnless(TRIGRAM, "SQLite trigram indexing unavailable")
    def test_append_reuses_only_verified_rows_and_pairs_split_calls(self):
        self.user("Keep the API.")
        self.output("old payload 82\npassword=hidden-value")
        self.row("response_item", type="function_call", call_id="hidden-call-id", name="files")
        offset = self.path.stat().st_size
        self.prepare()
        self.reset(258400, 18000)
        self.start()
        self.assertEqual(self.index.stat().st_mode & 0o777, 0o600)
        state = vcc.archive_index.checkpoint(self.index)
        self.assertNotIn("hidden-", json.dumps(state))
        self.assertNotIn("old payload", json.dumps(state))
        self.row("response_item", type="function_call_output", call_id="hidden-call-id", output="new payload 19")
        self.user("Finish the task.")
        with patch.object(vcc, "tool_text", wraps=vcc.tool_text) as clean:
            warm = self.summary_body()
            clean.assert_called_once_with("new payload 19")
        self.assertEqual(json.loads(self.pending.read_bytes())["reused_bytes"], offset)
        self.assertIn("old payload 82", warm)
        self.assertIn("files: new payload 19", warm)
        self.assertFalse(vcc.lookup("search", "new payload"))
        with zipfile.ZipFile(self.pending.with_suffix(".zip")) as z:
            appended = {n: z.read(n) for n in z.namelist()}
        self.index.unlink()
        self.assertEqual(warm, self.summary_body())
        self.assertEqual(json.loads(self.pending.read_bytes())["reused_bytes"], 0)
        with zipfile.ZipFile(self.pending.with_suffix(".zip")) as z:
            self.assertEqual(appended, {n: z.read(n) for n in z.namelist()})

    @unittest.skipUnless(TRIGRAM, "SQLite trigram indexing unavailable")
    def test_indexed_lookup_and_automatic_recall_beyond_recent_results(self):
        self.user("Review the build.")
        self.output("padding " * 700 + "HafenTor code 42" + " tail" * 2500)
        self.output("检查路径 code 84")
        for i in range(300):
            self.output(f"unrelated item {i} " + "more " * 90)
        self.prepare()
        self.reset(258400, 18000)
        self.start()
        with patch.object(zipfile.ZipFile, "read", autospec=True, side_effect=zipfile.ZipFile.read) as read:
            self.assertEqual(vcc.lookup("search", "HAFENTOR")[0]["row"], 4)
            self.assertEqual(vcc.lookup("search", "Aqueduct"), [])
            self.assertEqual(read.call_count, 1)
        self.user("Investigate HafenTor and 检查路径.")
        body = self.summary_body()
        self.assertIn("HafenTor code 42", body)
        self.assertIn("检查路径 code 84", body)

    @unittest.skipUnless(TRIGRAM, "SQLite trigram indexing unavailable")
    def test_literal_search_matches_scan_including_unicode_and_punctuation(self):
        self.user("Inspect the fixture.")
        for i in range(12):
            self.output(f"İſK.{i} δέλτα 检查路径 abc*def\nA «quote» abcd abcxyz")
        self.prepare()
        self.reset(258400, 18000)
        self.start()
        queries = ("isk", "δΈΛΤΑ", "检查路径", "abc*def", "abcxyz", "abcd abc", "ab", "«", "def\nA")
        indexed = [vcc.lookup("search", query, 4) for query in queries]
        self.assertTrue(all(len(page) == 5 for page in indexed))
        self.index.write_bytes(b"damaged")
        self.assertEqual(indexed, [vcc.lookup("search", query, 4) for query in queries])
        self.assertTrue(self.summary_body())
        self.assertEqual(json.loads(self.pending.read_bytes())["reused_bytes"], 0)

    def test_no_trigram_and_legacy_archive_lookup(self):
        self.user("Inspect the build.")
        with patch.object(vcc.archive_index, "update", side_effect=vcc.sqlite3.OperationalError(
                "no such tokenizer: trigram")):
            self.prepare()
        self.reset(258400, 18000)
        self.start()
        self.assertFalse(self.index.exists())
        self.assertEqual(vcc.lookup("search", "inspect")[0]["row"], 2)
        with zipfile.ZipFile(self.archive, "a") as z:
            z.comment = json.dumps(json.loads(z.comment)[:2]).encode()
        self.assertEqual(vcc.lookup("search", "inspect")[0]["row"], 2)
        self.assertTrue(self.summary_body())
        self.assertEqual(json.loads(self.pending.read_bytes())["reused_bytes"], 0)

    def test_changed_prefix_rejects_stale_lookup_and_rebuilds_handoff(self):
        self.user("Keep blue")
        self.prepare()
        self.path.write_bytes(self.path.read_bytes().replace(b"blue", b"gold"))
        self.reset(258400, 18000)
        summary = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Keep gold", summary)
        self.assertNotIn("blue", summary)
        self.path.write_bytes(self.path.read_bytes().replace(b"gold", b"grey"))
        with self.assertRaisesRegex(ValueError, "stale"):
            vcc.lookup("read", 2)
        self.assertFalse(self.index.exists())
        self.assertIn("Keep grey", self.summary_body())

    def test_refit_includes_late_pre_reset_input_only(self):
        self.user("Check test results")
        self.prepare()
        self.user("Correction. Keep dispatch paused.")
        self.reset(258400, 18000)
        self.user("After reset")
        text = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Keep dispatch paused.", text)
        self.assertNotIn("After reset", text)
        self.assertEqual(vcc.lookup("search", "dispatch")[0]["row"], 3)
        self.assertFalse(vcc.lookup("search", "After reset"))

    def test_image_only_latest_request_stops_instead_of_reusing_previous_task(self):
        self.user("Prior task")
        self.item("UserMessage", content=[{"type": "image", "url": "hidden-image"}])
        with self.assertRaisesRegex(ValueError, "no visible user message"):
            self.prepare()
        self.user("New task")
        self.assertNotIn("hidden-image", self.summary_body())

    def test_damaged_staged_or_committed_zip_is_rebuilt_from_source(self):
        self.user("Remember the build")
        self.output("Original result")
        self.prepare()
        self.pending.with_suffix(".zip").write_bytes(b"damaged")
        self.reset(258400, 18000)
        self.assertIn("Original result", self.start()["hookSpecificOutput"]["additionalContext"])
        self.assertTrue(vcc.lookup("search", "Original result"))
        self.archive.write_bytes(b"damaged")
        self.assertIn("Original result", self.summary_body())
        self.assertEqual(json.loads(self.pending.read_bytes())["reused_bytes"], 0)

    def test_rewritten_native_reset_cleans_all_pending_files(self):
        self.user("Keep blue")
        self.prepare()
        self.path.write_bytes(self.path.read_bytes().replace(b"blue", b"gold"))
        self.row("compacted", message="native summary", replacement_history=[])
        self.assertIsNone(self.start())
        self.assertEqual(list(self.pending.parent.iterdir()), [])

    def test_zip_replacement_rollback_and_clear(self):
        self.user("Goal")
        self.output("keep")
        self.user("Discard last turn")
        self.output("removed fact")
        self.prepare()
        self.reset(258400, 18000)
        self.start()
        self.assertTrue(vcc.lookup("search", "removed fact"))
        self.row("event_msg", type="thread_rolled_back", num_turns=1)
        with self.assertRaises(ValueError):
            vcc.lookup("search", "removed fact")
        self.assertFalse(self.archive.exists())
        self.assertFalse(self.index.exists())
        self.assertFalse(self.pending.exists())
        for n in range(2):
            self.user(f"Continue {n}")
            self.output("large page " * 200)
            self.prepare()
            self.reset(258400, 18000)
            self.start()
            self.assertFalse(vcc.lookup("search", "removed fact"))
            self.assertEqual(len(vcc.lookup("search", "Continue")), n + 1)
            self.assertCountEqual(self.archive.parent.iterdir(), [self.archive, self.index] if TRIGRAM else [self.archive])
        row = vcc.lookup("search", "large page")[0]["row"]
        self.assertEqual(vcc.lookup("read", row)["next"], 1000)
        self.assertTrue(vcc.lookup("read", row, 1000)["text"])
        self.start("clear")
        self.assertFalse(self.archive.exists())
        self.assertFalse(self.index.exists())

    def test_stale_lookup_keeps_newer_staged_reset(self):
        self.user("First task")
        self.user("Discard this")
        self.prepare()
        self.reset(258400, 18000)
        self.start()
        self.row("event_msg", type="thread_rolled_back", num_turns=1)
        self.user("New request")
        self.prepare()
        with self.assertRaisesRegex(ValueError, "stale"):
            vcc.lookup("search", "Discard this")
        self.assertTrue(self.pending.with_suffix(".zip").is_file())
        self.assertIn("New request", self.pending.read_text())

    @unittest.skipUnless(vcc.sys.version_info >= (3, 14), "stdlib zstd requires Python 3.14")
    def test_compressed_transcript_remains_searchable_until_detached(self):
        from compression import zstd

        self.user("Look for the original request.")
        self.prepare()
        self.reset(258400, 18000)
        self.start()
        compressed = self.path.with_suffix(".jsonl.zst")
        compressed.write_bytes(zstd.compress(self.path.read_bytes()))
        self.path.unlink()
        vcc.sweep_archives()
        self.assertEqual(vcc.lookup("search", "original request")[0]["row"], 2)
        for path in (self.path, compressed):
            self.assertIsNone(self.prompt("request", transcript_path=str(path)))
        compressed.unlink()
        vcc.sweep_archives()
        self.assertFalse(self.archive.exists())
        self.assertFalse(self.index.exists())

    def test_zip_sweep_only_removes_detached_chats(self):
        self.user("Remember the new task")
        self.prepare()
        self.reset(258400, 18000)
        self.start()
        other = self.archive.parent / "unrelated.zip"
        other.write_bytes(b"untouched")
        with patch.object(zipfile, "ZipFile") as opened:
            vcc.sweep_archives()
            opened.assert_not_called()
        self.assertTrue(self.archive.exists())
        self.assertTrue(self.pending.exists())
        self.path.rename(self.path.with_suffix(".moved"))
        self.start("startup")
        self.assertFalse(self.archive.exists())
        self.assertFalse(self.index.exists())
        self.assertFalse(self.pending.exists())
        self.assertTrue(other.exists())

    def test_desktop_delegation_is_data(self):
        self.item("FunctionCallOutput", namespace="codex_app", name="create_thread",
                  output="<codex_delegation><input>Check a sample</input></codex_delegation>")
        self.item("AgentMessage", content=[{"type": "Text", "text": "B57"}])
        self.prepare()
        self.row("compacted", message="", replacement_history=[])
        text = self.start()["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Delegated task: Check a sample", text)
        self.assertIn("B57", text)
        self.assertNotIn("user: Check a sample", text)

    def test_only_plain_delegation_envelopes_are_parsed(self):
        self.user("Keep the original request")
        for raw in ("<!DOCTYPE codex_delegation><codex_delegation><input>Skip</input></codex_delegation>",
                    "<codex_delegation><input>Skip</input><!ENTITY invalid></codex_delegation>"):
            self.item("FunctionCallOutput", namespace="codex_app", name="create_thread", output=raw)
        with patch.object(vcc.ET, "fromstring") as parse:
            self.assertNotIn("Skip", self.summary_body())
            parse.assert_not_called()

    def test_instruction_priority_and_dynamic_lists(self):
        requests = ["Keep `inventory` unchanged.\n    Preserve this indentation.",
                    "Finish the revision. " + "元<🛶> " * 330 + "No release."]
        self.user(requests[0])
        for i in range(100):
            self.item("CommandExecution", command=["inspect", str(i)], exit_code=0)
            self.item("FileChange", status="completed", changes={f"lib/{i}.py": {"type": "update"}})
        self.item("AgentMessage", content=[{"type": "Text", "text": "very long " * 7000}])
        self.output("a very large result " * 9000)
        self.user(requests[1])
        body = self.summary_body()
        for request in requests:
            self.assertEqual(body.count(request), 1)
        front = body.split(vcc.projector.LOG_HEADING)[0]
        self.assertGreater(front.count("- lib/"), 16)
        self.assertGreater(front.count("- `inspect "), 6)
        pending = json.loads(self.pending.read_bytes())
        allowance = 16000 + sum(len(vcc.quote(vcc.message_excerpt(r)).encode()) for r in requests)
        self.assertLessEqual(len(pending["summary"].encode()), allowance)

    def test_user_requests_displace_tool_excerpts_if_space_runs_out(self):
        self.row("event_msg", type="task_started", model_context_window=12000)
        self.user("A" + " one" * 1400)
        self.output("heavy output " * 2000)
        self.user("B" + " two" * 1300)
        body = self.summary_body()
        self.assertIn("A" + " one" * 1400, body)
        self.assertIn("B" + " two" * 1300, body)

    def test_short_requests_survive_oversized_goal(self):
        self.user("Begin " + "north " * 12000 + "end")
        self.user("Keep all of this: " + "晴 " * 7500 + "west")
        self.user("Last instruction")
        body = self.summary_body()
        self.assertIn("Keep all of this: " + "晴 " * 7500 + "west", body)
        for text in ("Begin north", "north end", "Last instruction"):
            self.assertIn(text, body)

    def test_spare_room_returns_to_oversized_middle_request(self):
        self.user("Keep literal whitespace.  ")
        self.user("Do not release. " + "north " * 20000 + "Only run tests.")
        self.user("Continue.")
        body = self.summary_body()
        self.assertIn("Keep literal whitespace.  \n", body)
        self.assertIn("Do not release.", body)
        self.assertIn("Only run tests.", body)
        self.assertGreater(len(body), vcc.MAX_BYTES - 1000)

    def test_command_before_its_result(self):
        self.user("Inspect the build")
        self.item("CommandExecution", command=["inspect"], exit_code=7)
        body = self.summary_body()
        self.assertLess(body.index("→ terminal"), body.index("← terminal"))

    def test_distinct_long_commands_cannot_fix_each_other(self):
        self.user("Test both shards")
        def run(shard, code):
            cmd = "pytest " + "file.py " * 510 + f"--shard {shard} " + "tail.py " * 30
            self.item("CommandExecution", command=["sh", "-c", cmd], exit_code=code)
        run(1, 1)
        run(2, 0)
        body = self.summary_body()
        self.assertIn("## Blocked", body)
        self.assertNotIn("fixed at", body)
        run(1, 0)
        self.assertIn("fixed at", self.summary_body())

    def test_old_header_on_resume_does_not_duplicate_a_delivered_summary(self):
        self.user("Resume this old session.")
        self.prepare()
        pending = json.loads(self.pending.read_bytes())
        old = pending["summary"].replace(vcc.HEADER, vcc.PREVIOUS_HEADER, 1)
        self.pending.unlink()
        vcc.save(self.receipt, {"status": "delivered", "summary_sha256": vcc.digest(old)})
        self.reset(258400, 18000)
        self.row("response_item", type="message", role="developer", content=[{"text": old}])
        self.assert_guide(self.start("resume"))
        self.assertEqual(json.loads(self.receipt.read_bytes())["status"], "delivered")


class ToolIndexTests(unittest.TestCase):
    def test_tool_index_only_adds_omitted_sanitized_references(self):
        fill = '🙂漢<>"\\' * 1000
        data = vcc.tool_text(
            "visible/start.py " + fill + "\nlib/prüfen.py\nMissingNodeError\n"
            "password=private/hidden.py\n<think>thought/hidden.py</think>\n" + fill * 3)
        rows = [(9, "exec", data), (20, "exec", "confirm/check.py succeeded")]
        text = vcc.tool_section(rows, 4600)
        self.assertIn("[#20] exec: confirm/check.py succeeded", text)
        self.assertEqual(text.count("confirm/check.py"), 1)
        self.assertEqual(text.count("visible/start.py"), 1)
        self.assertNotIn("hidden.py", text)
        index = text.split("## Tool references", 1)[1]
        self.assertIn("[#9] lib/prüfen.py", index)
        self.assertIn("[#9] MissingNodeError", index)
        self.assertLessEqual(len(vcc.quote(text).encode()) - 2, 4600)
        self.assertNotIn("## Tool references", vcc.tool_section(rows[1:], 4600))

    def test_tool_index_counts_each_row_once_and_links_to_latest_occurrence(self):
        fill = "padding " * 900
        rows = [(3, "exec", fill + "apps/parser.py " + fill * 3),
                (4, "exec", fill + "apps/parser.py MissingNodeError " + fill * 3),
                (7, "exec", fill + "other/path.py " * 100 + fill * 3)]
        actual = vcc.tool_section(rows, 4200)
        self.assertEqual(actual, vcc.tool_section(rows, 4200))
        index = actual.split("## Tool references", 1)[1]
        self.assertLess(index.index("[#4] apps/parser.py"), index.index("[#7] other/path.py"))
        self.assertEqual(actual.count("apps/parser.py"), 1)
        self.assertEqual(actual.count("other/path.py"), 1)
        self.assertIn("[#4] MissingNodeError", index)

    def test_tool_index_limits_large_listings_and_preserves_small_results(self):
        paths = "\n".join(f"src/漢/mod_{n}.py" for n in range(6000))
        rows = [(3, "exec", "done 27"), (6, "exec", paths), (7, "exec", "abc/" * 50000)]
        for room in (0, 40, 1000, 3000, 3600, 8000):
            with self.subTest(room=room):
                actual = vcc.tool_section(rows, room)
                self.assertLessEqual(len(vcc.quote(actual).encode()) - 2, room)
                if room >= 1000:
                    self.assertIn("[#3] exec: done 27", actual)
                if room >= 3600:
                    _, index = actual.split("\n\n## Tool references", 1)
                    self.assertLessEqual(len(vcc.quote("\n\n## Tool references" + index).encode()) - 2, 1536)
                    self.assertTrue(all(row.startswith("[#6] src/漢/") for row in index.splitlines()[1:]))
