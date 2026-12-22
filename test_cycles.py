"""Replay a growing synthetic transcript through 100 complete hook cycles."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

import codex_vcc as vcc


class CycleTests(unittest.TestCase):
    def test_hundred_resets(self):
        home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        sid = str(uuid4())
        self.enterContext(patch.object(vcc, "HOME", home))
        self.enterContext(patch.dict(os.environ, CODEX_THREAD_ID=sid))
        path = home / "sessions" / f"rollout-{sid}.jsonl"
        path.parent.mkdir()
        receipt = home / "vcc/checks" / f"{sid}.json"

        def append(record, **payload):
            with path.open("a", encoding="utf-8") as out:
                print(json.dumps({"type": record, "payload": payload}), file=out)

        def user(text):
            append("event_msg", type="item_completed",
                   item={"type": "UserMessage", "content": [{"type": "text", "text": text}]})

        def hook(name, **fields):
            return vcc.handle(dict(session_id=sid, transcript_path=str(path), hook_event_name=name, **fields))

        append("session_meta", id=sid)
        goal = "Keep the original dispatch schedule."
        user(goal)
        append("response_item", type="function_call", call_id="a", name="exec")
        append("response_item", type="function_call_output", call_id="a",
               output="east " * 800 + "lane K-173\n" + "west " * 2400)
        for n in range(1, 101):
            if n == 51:
                append("event_msg", type="thread_rolled_back", num_turns=1)
            latest = f"Inspect batch {n}."
            user(latest)
            hook("PreCompact", trigger="auto")
            append("compacted", message="", replacement_history=[])
            text = hook("SessionStart", source="compact")["hookSpecificOutput"]["additionalContext"]
            self.assertLessEqual(len(text.encode()), vcc.MAX_BYTES)
            self.assertEqual(text.count(vcc.HEADER), 1)
            self.assertEqual(text.count(goal), 1)
            self.assertIn(latest, text)
            append("response_item", type="message", role="developer", content=[{"text": text}])
            hook("PostModelRequest")
            self.assertEqual(json.loads(receipt.read_bytes())["status"], "delivered")

        self.assertNotIn("lane K-173", text)
        self.assertEqual(vcc.lookup("read", "2")["text"], "user: " + goal)
        hit, = vcc.lookup("search", "lane K-173")
        self.assertEqual(hit["row"], 4)
        self.assertIn("lane K-173", vcc.lookup("read", "4", hit["offset"])["text"])
        self.assertFalse(vcc.lookup("search", "Inspect batch 50."))
        self.assertFalse(vcc.lookup("search", vcc.HEADER))
