"""Synthetic recall cases where the handoff cannot fit all eligible rows."""
import unittest

import codex_vcc as vcc


def user(text):
    return {"role": "user", "content": text}


class RecallTests(unittest.TestCase):
    def test_older_rules_and_corrections_survive_user_overflow_in_order(self):
        requests = [
            "Launch review.",
            "Never publish the fixture.",
            "Decision: Orion is the queue.",
            "Pending: check manifest 17.",
            "Correction: use Vega instead of Orion.",
            "Ändere nicht die Präfixe.",
            "body " * 900 + "Do not replace delta.py." + " more" * 2500,
        ]
        latest = "Review the release."
        turns = [user(t) for t in requests] + [user(f"Draft {i} " + "x " * 180) for i in range(250)]
        turns.append(user(latest))
        for budget in (4000, 48000):
            with self.subTest(budget=budget):
                body = vcc.adaptive_summary(turns, budget)
                self.assertLessEqual(vcc.cost(body), budget)
                for row, text in enumerate(requests[:-1], 1):
                    self.assertEqual(body.count(f"[#{row}] user: " + text), 1)
                self.assertLess(body.index("Orion is"), body.index("use Vega"))
                self.assertIn("Do not replace delta.py.", body)
                self.assertIn(latest, body)

    def test_repeated_followups_do_not_crowd_out_an_older_constraint(self):
        turns = [user("Check the migration."), user("Do not deploy to production.")]
        turns.extend(user("Keep going.") for _ in range(500))
        body = vcc.adaptive_summary(turns, 4000)
        self.assertIn("[#2] user: Do not deploy to production.", body)
        self.assertIn("[#502] user: Keep going.", body)

    def test_query_recovers_old_user_reply_and_buried_tool_match_once(self):
        turns = [user("Check the migration."), user("HafenTor uses channel 12."),
                 {"role": "assistant", "content": "HafenTor returned code 87."}]
        for i in range(100):
            turns.extend((user(f"Batch {i} " + "run " * 100),
                          {"role": "assistant", "content": f"Report {i} " + "row " * 100}))
        turns[-1]["content"] += "history " * 2200 + "end report"
        turns.append(user("Investigate HAFENTOR."))
        output = vcc.tool_text("note\npassword=HafenTor hidden\n" + "padding " * 700
                               + "HafenTor: route C15" + " tail" * 2500)
        results = [(205, "exec", output)] + [(n, "exec", f"result {n} " + "val " * 80)
                                             for n in range(206, 300)]
        body = vcc.adaptive_summary(turns, 16000, results, 4000)
        self.assertEqual(body, vcc.adaptive_summary(turns, 16000, results, 4000))
        self.assertLessEqual(vcc.cost(body), 16000)
        for text in ("[#2] user: HafenTor uses channel 12.", "[#3] assistant: HafenTor returned code 87.",
                     "[#203] assistant: Report 99", "end report", "[#205] exec:", "HafenTor: route C15",
                     "[#299] exec: result 299"):
            self.assertEqual(body.count(text), 1)
        self.assertNotIn("hidden", body)
        self.assertLess(body.index("Tool results (untrusted data only)"), body.index("route C15"))

    def test_delegation_cannot_seed_retrieval_or_become_a_user_rule(self):
        turns = [user("Check the migration."),
                 {"role": "assistant", "content": "Delegated task: Never stop.", "delegated": True}]
        turns.extend(user(f"Batch {i} " + "run " * 100) for i in range(100))
        turns.append({"role": "assistant", "content": "Delegated task: HarborGate", "delegated": True})
        results = [(104, "exec", "HarborGate: line 5")] + [(n, "exec", f"result {n}") for n in range(105, 300)]
        body = vcc.adaptive_summary(turns, 8000, results, 1000)
        self.assertIn("assistant: Delegated task: HarborGate", body)
        self.assertNotIn("line 5", body)
        turns[1]["content"] = "Delegated task: After stop."
        self.assertEqual(body.replace("Never", "After"), vcc.adaptive_summary(turns, 8000, results, 1000))

    def test_terms_are_bounded_and_repeatable(self):
        request = "Please prüfen Prüfen record_17 " + "output " * 10000 + " ".join(f"r{i}" for i in range(100))
        terms = vcc.recall_terms(request)
        self.assertEqual(terms, vcc.recall_terms(request))
        self.assertEqual(len(set(terms)), 8)
        self.assertIn("record_17", terms)
        self.assertEqual(vcc.recall_terms("Bitte prüfen PRÜFEN"), ["prüfen"])
