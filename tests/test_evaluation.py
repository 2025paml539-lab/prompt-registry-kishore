"""The evaluation harness with a fake model: it checks the code, not any model. These are NOT results."""
import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from eval import evaluate as ev  # noqa: E402
from eval.llm import ChatResult, strip_think  # noqa: E402
from eval.metrics import extract_json, percentile, set_f1  # noqa: E402

CFG = yaml.safe_load((ROOT / "models" / "config.yaml").read_text(encoding="utf-8"))


def gold_text(pid, case):
    g = dict(case["expected"][pid])
    if pid == "decision_summariser":
        words = {"MISSING_DOCUMENTS": "missing documents", "CIBIL_MISSING": "no CIBIL score", "MISSED_REPAYMENTS_OVER_LIMIT": "missed repayments"}
        g["summary"] = f"The application is {g['decision']}. " + "; ".join(words[r] for r in g["reasons"]) + " in the file for this applicant."
    return json.dumps(g)


class SequenceClient:
    """Answers the n-th call with the n-th prepared text."""
    def __init__(self, texts):
        self.texts, self.i = list(texts), 0

    def chat(self, messages, params):
        t = self.texts[self.i] if self.i < len(self.texts) else self.texts[-1]
        self.i += 1
        return ChatResult(t, 100, 50, 0.01)


class TestHarness(unittest.TestCase):
    def test_golden_set_is_valid(self):
        self.assertEqual(ev.check_golden(), 0)
        cases = ev.load_golden()
        self.assertGreaterEqual(len(cases), 20)
        self.assertGreaterEqual(sum(c["edge"] for c in cases), 4)

    def test_a_model_that_returns_the_gold_scores_perfectly(self):
        cases = ev.load_golden()
        prompts = ev.PROMPT_ORDER
        texts = [gold_text(p, c) for p in prompts for c in cases if ev.stage_input(p, c) is not None]
        with tempfile.TemporaryDirectory() as d:
            rows = ev.evaluate_model("qwen3-8b", CFG, prompts, "latest", True, cases, Path(d), client=SequenceClient(texts), log=lambda s: None)
            self.assertEqual(len(rows), 4)
            for r in rows:
                self.assertEqual(r["valid_first_pass"], 1.0, r["prompt"])
                self.assertEqual(r["all_correct"], 1.0, r["prompt"])
                self.assertEqual(r["policy_violations"], 0)
            self.assertTrue((Path(d) / "qwen3-8b" / "application_extractor@1.0.0.jsonl").exists())
            ev.update_summary(rows, Path(d) / "summary.csv")
            table = list(csv.DictReader((Path(d) / "summary.csv").open(encoding="utf-8")))
            self.assertEqual(len(table), 4)

    def test_repair_is_reported_separately_from_first_pass(self):
        cases = ev.load_golden()[:1]
        good = gold_text("risk_flagger", cases[0])
        with tempfile.TemporaryDirectory() as d:
            rows = ev.evaluate_model("qwen3-8b", CFG, ["risk_flagger"], "1.1.0", True, cases, Path(d),
                                     client=SequenceClient(["this is not json", good]), log=lambda s: None)
        r = rows[0]
        self.assertEqual(r["valid_first_pass"], 0.0)
        self.assertEqual(r["valid_after_repair"], 1.0)
        self.assertEqual(r["err_json_parse"], 1)

    def test_a_consistent_but_wrong_answer_is_a_policy_violation_not_a_schema_error(self):
        case = ev.load_golden()[5]                                   # G06: exactly 10 missed repayments, APPROVED
        wrong = {"total_missed_repayments": 12, "cibil_present": True, "flags": ["MISSED_REPAYMENTS_OVER_LIMIT"], "risk_level": "HIGH"}
        with tempfile.TemporaryDirectory() as d:
            rows = ev.evaluate_model("qwen3-8b", CFG, ["risk_flagger"], "1.1.0", False, [case], Path(d),
                                     client=SequenceClient([json.dumps(wrong)]), log=lambda s: None)
        r = rows[0]
        self.assertEqual(r["valid_first_pass"], 1.0)                 # it satisfies the schema
        self.assertEqual(r["all_correct"], 0.0)
        self.assertGreaterEqual(r["policy_violations"], 1)           # but the total contradicts the extraction

    def test_a_rule_breaking_answer_is_a_business_rule_error(self):
        case = ev.load_golden()[5]
        bad = {"total_missed_repayments": 11, "cibil_present": True, "flags": [], "risk_level": "LOW"}
        with tempfile.TemporaryDirectory() as d:
            rows = ev.evaluate_model("qwen3-8b", CFG, ["risk_flagger"], "1.1.0", False, [case], Path(d),
                                     client=SequenceClient([json.dumps(bad)]), log=lambda s: None)
        self.assertEqual(rows[0]["err_business_rule"], 1)

    def test_non_application_case_is_only_scored_on_the_extractor(self):
        case = next(c for c in ev.load_golden() if c["id"] == "G17")
        self.assertIsNotNone(ev.stage_input("application_extractor", case))
        for p in ("risk_flagger", "document_validator", "decision_summariser"):
            self.assertIsNone(ev.stage_input(p, case))


class TestHelpers(unittest.TestCase):
    def test_json_extraction_and_think_stripping(self):
        self.assertEqual(extract_json('```json\n{"a": 1}\n```'), {"a": 1})
        self.assertEqual(extract_json('Here you go: {"a": {"b": 2}} thanks'), {"a": {"b": 2}})
        with self.assertRaises(ValueError):
            extract_json("no json here")
        self.assertEqual(strip_think("<think>reasoning {x}</think>{\"a\": 1}"), '{"a": 1}')

    def test_percentile_and_f1(self):
        self.assertAlmostEqual(percentile([1, 2, 3, 4, 5], 50), 3)
        self.assertAlmostEqual(percentile([1, 2, 3, 4, 5], 95), 4.8)
        self.assertEqual(set_f1([], []), 1.0)
        self.assertEqual(set_f1(["a"], ["b"]), 0.0)
        self.assertAlmostEqual(set_f1(["a", "b"], ["a"]), 2 / 3)


if __name__ == "__main__":
    unittest.main()
