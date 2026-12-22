"""Formatting should not crowd out the subject of a question."""
import unittest

import recall


class QueryTests(unittest.TestCase):
    def test_batch_labels_and_formatting_do_not_consume_term_slots(self):
        prompt = """Questions:
Q1: Which Aurora port?
[Q2] Where is Polaris?
**Q3.** Who owns the queue?
Question #123) Where is staging?
123. Check src/main.py
Q6 (one answer) What version? A) NOT_STATED
Q7 — Which --dry-run flag?
"Q8": Where is v1.2.3?
Output format: JSON with question_ids.
Return only JSON with NOT_PROVIDED for missing values."""
        terms = recall.terms(prompt)
        self.assertEqual(len(terms), 8)
        self.assertEqual({word for word in terms if recall.identifier(word)},
                         {"src/main.py", "--dry-run", "1.2.3"})
        self.assertIn("aurora", terms)

    def test_labels_do_not_gate_matches_on_the_actual_subject(self):
        terms = recall.terms("Q1: Which Meridian port?\nA) NOT_STATED")
        hit, = recall.ranked([(1, "assistant", "Meridian port 9876."), (2, "user", "Q1: NOT_STATED")], terms)
        self.assertEqual(hit[0], 1)

    def test_standalone_identifiers_and_quarters_still_work(self):
        for question, term in (("Q1 budget?", "q1"), ("Q2: What was the Q1 budget?", "q1"),
                               ("Why is NOT_STATED set?", "not_stated"),
                               ("Inspect exit code\n127\nfirst", "127"), ("123.45 failed", "123.45"), ("Q1.py failed", "q1.py")):
            self.assertIn(term, recall.terms(question))
