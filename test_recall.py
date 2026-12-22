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


class PassageTests(unittest.TestCase):
    def hits(self, question, *rows):
        return vcc.prompt_hits(dict(enumerate(rows, 1)), vcc.recall_terms(question),
                               bool(vcc.recall.live_hint(question)))

    def test_strong_identifiers_exclude_prefixes_and_wrong_files(self):
        for query, answer, wrong in (
            ("v0.8", "installed 0.8.2", "0.80 and 10.8 and 1.0.8"),
            ("lib/gate.py line 200", "lib/gate.py:200", "lib/gate.py.bak:200"),
            ("abcde01", "abcde01234567", "abcd001234567"),
            ("1234567", "ticket 1234567", "ref 12345678"),
            ("--dry-run", "--dry-run=true", "--dry-run-only"),
            ("Can you find --no-color?", "--no-color", "color --no-colors"),
        ):
            with self.subTest(query=query):
                hit, = self.hits(query, "exec: " + answer, "exec: " + wrong)
                self.assertEqual(hit["row"], 1)

    def test_generic_and_partial_matches_can_abstain(self):
        self.assertFalse(self.hits("Any work now?", "exec: network KNOWN_HEADERS", "user: work"))
        self.assertFalse(self.hits("Who founded Vega?", "exec: Vega output."))
        self.assertFalse(self.hits("Which node ran 0.8?", "exec: node ran 0.81.0"))
        self.assertFalse(self.hits("Why did builder.py fail?", "exec: builder.pyc failed"))

    def test_inflected_terms_corrections_and_current_status(self):
        self.assertEqual(self.hits("Did we fix Alpine?", "exec: Alpine fixed.")[0]["row"], 1)
        hits = self.hits("What is the high-level status of the Alpine rollout now?",
                         "exec: Alpine rollout failed.", "exec: Alpine rollout completed.")
        self.assertEqual(hits[0]["row"], 2)
        hits = self.hits("Which Polar channel?", "user: Correction. Use Polar channel blue.",
                         "exec: Polar channel green.", "exec: Channels printed.")
        self.assertEqual(hits[0]["row"], 1)
        self.assertTrue(self.hits("Did the compact succeed on Atlas?", "exec: Atlas compaction passed."))

    def test_long_log_cannot_pool_distant_words_and_offsets_are_exact(self):
        row = "exec: " + "α\n" * 300 + "Gatekeeper timeout at socket 187.\n" + "next line\n" * 100
        hits = self.hits("Gatekeeper timeout", row, "exec: Gatekeeper\n" + "noise " * 900 + "timeout.")
        hit = hits[0]
        self.assertEqual(hit["row"], 1)
        self.assertIn("Gatekeeper timeout at socket 187.", hit["text"])
        self.assertTrue(row.startswith(hit["text"], hit["offset"]))
        self.assertEqual(row[hit["offset"] - 1], "\n")
        self.assertTrue(hit["text"].endswith("next line"))

    def test_rare_passage_and_command_prefix(self):
        rows = ["exec: frequent flag passed"] * 10 + ["exec: flag Nebula", "terminal echo Nebula: ready"]
        self.assertEqual(self.hits("Nebula flag", *rows)[0]["row"], 11)
        self.assertIn("terminal echo Nebula", self.hits("Nebula", rows[-1])[0]["text"])

    def test_signatures_preserve_order_and_negations(self):
        signature = vcc.recall.signature
        self.assertEqual(signature("Gate passed. Retry 3."), signature("gate  passed. Retry 2."))
        self.assertNotEqual(signature("Use A instead of B"), signature("Use B instead of A"))
        self.assertNotEqual(signature("Use A"), signature("Do not use A"))
        self.assertNotEqual(signature("Use 1.2"), signature("Use 1.3"))

    def test_outcome_at_end_of_repeated_log_and_live_question(self):
        log = "exec: " + ("Tundra build pending.\n" * 250) + "Tundra build verified."
        hit, = self.hits("Tundra build", log)
        self.assertIn("verified", hit["text"])
        self.assertIn("verify live", vcc.recall.live_hint("Which version are we on?"))
        self.assertFalse(vcc.recall.live_hint("What version did we use in November?"))


class PrecisionTests(unittest.TestCase):
    def test_synonyms_are_one_vote_and_need_a_subject(self):
        words = vcc.recall_terms("Who owns Boreal?")
        rows = {1: "assistant: Boreal has its own update channel.",
                2: "assistant: Responsible for Boreal is Ida.",
                3: "exec: Assigned owner responsible for other projects."}
        hit, = vcc.prompt_hits(rows, words)
        self.assertEqual(hit["row"], 2)
        words = vcc.recall_terms("Boreal owner responsible")
        self.assertFalse(vcc.prompt_hits({3: rows[3]}, words))
        self.assertLessEqual(len(vcc.recall.index_terms(["price", "location", "owner", "rollback",
                                                       "preference", "fix", "select", "remove"])), 8)

    def test_revisions_keep_later_evidence_and_allow_explicit_history(self):
        words = vcc.recall_terms("Which Polar channel?")
        rows = {1: "user: Decision: Polar channel green.",
                2: "user: Correction: use Polar channel blue.",
                3: "user: From now on use Polar channel red.",
                4: "assistant: Correction: Polar channel blue.",
                5: "user: Correction: use Lunar channel orange."}
        hits = vcc.prompt_hits(rows, words)
        self.assertEqual(hits[0]["row"], 3)
        self.assertTrue(all(hit["row"] >= 3 for hit in hits))
        self.assertIn(1, [hit["row"] for hit in vcc.prompt_hits(rows, words, historical=True)])
        rows[6] = "user: Use Polar channel yellow."
        hit, = vcc.prompt_hits(rows, words)
        self.assertEqual(hit["row"], 6)

    def test_followups_respect_explicit_subjects_and_ordered_pairs(self):
        self.assertFalse(vcc.recall.reference("Is it true Vega failed?", ["true", "vega", "fail"]))
        for pronoun, anchor in (("former", "arcadia"), ("latter", "arc")):
            turns = [user("Compare Arcadia and Arc."), user(f"What was the {pronoun}'s deadline?")]
            self.assertEqual(vcc.handoff_query(turns), ([anchor, "deadline"], anchor))
        self.assertEqual(vcc.handoff_query([user("Review Atlas and Mercury."), user("Which port did it use?")]),
                         ([], None))

    def test_handoff_focus_matches_previous_user_subject(self):
        turns = [user("Review Castor."), user("What was its deadline?")]
        results = [(3, "exec", "padding " * 900 + "Castor due Monday. " + "tail " * 2000)]
        results.extend((n, "exec", f"Other deadline {n} " + "status " * 200) for n in range(4, 101))
        body = vcc.adaptive_summary(turns, 4000, results, 1000)
        self.assertIn("Castor due Monday", body)
        self.assertLessEqual(vcc.cost(body), 4000)

    def test_repeated_progress_leaves_space_for_distinct_evidence(self):
        turns = [user("Check the migration."), {"role": "assistant", "content": "Ticket P413."}]
        turns.extend({"role": "assistant", "content": "Still waiting on tests."} for _ in range(120))
        turns.extend(user("Keep going.") for _ in range(300))
        results = [(430, "exec", "Evidence R743.")] + [(i, "exec", "pending") for i in range(431, 600)]
        body = vcc.adaptive_summary(turns, 4000, results, 1000)
        self.assertLessEqual(vcc.cost(body), 4000)
        for text in ("Ticket P413.", "Still waiting on tests.", "Keep going.", "Evidence R743.", "pending"):
            self.assertEqual(body.count(text), 1)
        for text in ("[#122] assistant:", "[#422] user:", "[#599] exec:"):
            self.assertIn(text, body)
        self.assertEqual(vcc.adaptive_summary([user("Start"), user("Continue"), user("Continue")],
                                              4000).count("Continue"), 2)
