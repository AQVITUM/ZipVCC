"""Verify that the offline demo still matches its Content Security Policy."""
import base64
import hashlib
from pathlib import Path
import unittest


class DemoTests(unittest.TestCase):
    def test_offline_policy(self):
        page = (Path(__file__).parent / "docs/demo.html").read_text(encoding="utf-8")
        policy = page.split('http-equiv="Content-Security-Policy" content="', 1)[1].split('"', 1)[0]
        expected = ["default-src 'none'", "base-uri 'none'", "form-action 'none'"]
        for tag in ("script", "style"):
            self.assertEqual(page.count("<" + tag), 1)
            body = page.split(f"<{tag}>", 1)[1].split(f"</{tag}>", 1)[0]
            digest = base64.b64encode(hashlib.sha256(body.encode()).digest()).decode()
            expected.append(f"{tag}-src 'sha256-{digest}'")
        self.assertEqual(policy, "; ".join(expected))
