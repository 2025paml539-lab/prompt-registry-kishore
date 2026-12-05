"""Registry, schemas and policy. Offline: no model is called."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pydantic import ValidationError  # noqa: E402

import policy  # noqa: E402
from registry import Registry  # noqa: E402
from schemas.loan import (ApplicationExtraction, DecisionOutput, DocumentCheckOutput, INPUT_MODELS, OUTPUT_MODELS,  # noqa: E402
                          RiskOutput)

ALL7 = ["application_form", "photo_id", "pan_card", "address_proof", "income_proof", "bank_statements", "property_documents"]


def ext(**kw):
    base = dict(is_loan_application=True, applicant_name="Test Person", product="home_loan", loan_amount_inr=100000,
                cibil_score=750, active_loans=[], documents_submitted=ALL7)
    base.update(kw)
    return base


class TestRegistry(unittest.TestCase):
    def setUp(self):
        self.reg = Registry()

    def test_four_prompts_and_one_with_two_versions(self):
        listing = dict(self.reg.list())
        self.assertEqual(set(listing), {"application_extractor", "risk_flagger", "document_validator", "decision_summariser"})
        self.assertEqual(listing["risk_flagger"], ["1.0.0", "1.1.0"])
        self.assertEqual(self.reg.latest("risk_flagger"), "1.1.0")

    def test_every_prompt_has_the_required_metadata(self):
        for pid, versions in self.reg.list():
            for v in versions:
                spec = self.reg.get(pid, v)
                self.assertEqual((spec.id, spec.version), (pid, v))
                for key in ("owner", "description", "task_type", "input_schema", "output_schema", "template", "model_variants",
                            "default_params", "changelog", "created_at"):
                    self.assertTrue(getattr(spec, key), (pid, v, key))

    def test_few_shot_examples_are_valid_against_the_schemas(self):
        for pid, versions in self.reg.list():
            for v in versions:
                for shot in self.reg.get(pid, v).few_shots:
                    INPUT_MODELS[pid].model_validate(shot["input"])
                    OUTPUT_MODELS[pid].model_validate(shot["output"])

    def test_render_validates_input_and_resolves_the_model_variant(self):
        r = self.reg.render("risk_flagger", "1.1.0", model="qwen3-8b", extraction=ext())
        self.assertEqual([m["role"] for m in r.messages], ["system", "user"])
        self.assertIs(r.params["think"], False)
        self.assertEqual(r.variant, "qwen3-8b")
        self.assertIn("Test Person", r.messages[1]["content"])
        g = self.reg.render("risk_flagger", None, model="gpt-oss-20b", extraction=ext())
        self.assertEqual(g.params["reasoning_effort"], "low")
        d = self.reg.render("risk_flagger", None, model="deepseek-r1-14b", extraction=ext())
        self.assertTrue(d.params["strip_think_tags"])
        with self.assertRaises(ValidationError):              # a bad input fails before any model call
            self.reg.render("risk_flagger", "1.1.0", extraction={"is_loan_application": True})
        with self.assertRaises(KeyError):
            self.reg.get("risk_flagger", "9.9.9")

    def test_prompt_text_matches_the_policy_file(self):
        """The mandatory documents named in the document validator prompt are the ones in data/policy.yaml."""
        text = "\n".join(self.reg.get("document_validator").rules)
        for product in ("home_loan", "mortgage_loan"):
            for doc in policy.required_documents(product):
                self.assertIn(doc, text)
        self.assertEqual(policy.max_missed(), 10)
        self.assertIn("10", "\n".join(self.reg.get("risk_flagger", "1.1.0").rules))


class TestSchemas(unittest.TestCase):
    def test_extraction_rules(self):
        ApplicationExtraction.model_validate(ext())
        with self.assertRaises(ValidationError):
            ApplicationExtraction.model_validate(ext(product=None))                       # an application must name its product
        with self.assertRaises(ValidationError):
            ApplicationExtraction.model_validate(ext(cibil_score=950))                    # outside 300 to 900
        with self.assertRaises(ValidationError):
            ApplicationExtraction.model_validate(ext(documents_submitted=["pan_card", "pan_card"]))
        with self.assertRaises(ValidationError):
            ApplicationExtraction.model_validate(ext(is_loan_application=False))          # not an application: all else must be empty
        with self.assertRaises(ValidationError):
            ApplicationExtraction.model_validate({**ext(), "approved": True})             # an invented field is an error

    def test_risk_validator_encodes_rules_r2_and_r3(self):
        RiskOutput.model_validate({"total_missed_repayments": 10, "cibil_present": True, "flags": [], "risk_level": "LOW"})
        RiskOutput.model_validate({"total_missed_repayments": 11, "cibil_present": True, "flags": ["MISSED_REPAYMENTS_OVER_LIMIT"], "risk_level": "HIGH"})
        for bad in ({"total_missed_repayments": 11, "cibil_present": True, "flags": [], "risk_level": "LOW"},          # 11 must be flagged
                    {"total_missed_repayments": 10, "cibil_present": True, "flags": ["MISSED_REPAYMENTS_OVER_LIMIT"], "risk_level": "HIGH"},  # 10 must not
                    {"total_missed_repayments": 0, "cibil_present": False, "flags": [], "risk_level": "LOW"},          # missing CIBIL must be flagged
                    {"total_missed_repayments": 0, "cibil_present": True, "flags": [], "risk_level": "HIGH"}):          # HIGH needs a flag
            with self.assertRaises(ValidationError):
                RiskOutput.model_validate(bad)

    def test_document_and_decision_validators(self):
        DocumentCheckOutput.model_validate({"required": ALL7, "missing": [], "complete": True})
        with self.assertRaises(ValidationError):
            DocumentCheckOutput.model_validate({"required": ALL7, "missing": ["pan_card"], "complete": True})
        with self.assertRaises(ValidationError):
            DocumentCheckOutput.model_validate({"required": ALL7, "missing": ["property_valuation_report"], "complete": False})
        s = "x" * 40
        DecisionOutput.model_validate({"decision": "APPROVED", "reasons": [], "summary": s})
        with self.assertRaises(ValidationError):
            DecisionOutput.model_validate({"decision": "APPROVED", "reasons": ["CIBIL_MISSING"], "summary": s})
        with self.assertRaises(ValidationError):
            DecisionOutput.model_validate({"decision": "REJECTED", "reasons": [], "summary": s})
        with self.assertRaises(ValidationError):
            DecisionOutput.model_validate({"decision": "PENDING", "reasons": [], "summary": s})


class TestPolicy(unittest.TestCase):
    def test_the_three_rules(self):
        self.assertEqual(policy.decide(ext())["decision"], "APPROVED")
        self.assertEqual(policy.decide(ext(cibil_score=None))["reasons"], ["CIBIL_MISSING"])
        self.assertEqual(policy.decide(ext(documents_submitted=ALL7[:-1]))["reasons"], ["MISSING_DOCUMENTS"])
        ten = [{"lender": "A", "missed_repayments": 6}, {"lender": "B", "missed_repayments": 4}]
        self.assertEqual(policy.decide(ext(active_loans=ten))["decision"], "APPROVED")             # exactly 10 is within the limit
        eleven = [{"lender": "A", "missed_repayments": 7}, {"lender": "B", "missed_repayments": 4}]
        self.assertEqual(policy.decide(ext(active_loans=eleven))["reasons"], ["MISSED_REPAYMENTS_OVER_LIMIT"])
        mortgage = ext(product="mortgage_loan")                                                    # needs the valuation report as well
        self.assertEqual(policy.decide(mortgage)["reasons"], ["MISSING_DOCUMENTS"])


if __name__ == "__main__":
    unittest.main()
