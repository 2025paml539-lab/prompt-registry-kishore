"""Task metrics per prompt. Each scorer returns a dict of numbers between 0 and 1; `all_correct` is 1 only when every
field of the case is right. An invalid output is scored 0 on every metric by the caller."""
from __future__ import annotations

import json
import math
import re
from typing import Any, Dict, List, Optional


def extract_json(text: str) -> Any:
    """First JSON object in the reply. Tolerates a markdown fence and text around the object."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S).strip()
    start = t.find("{")
    if start < 0:
        raise ValueError("no JSON object in the reply")
    obj, _ = json.JSONDecoder().raw_decode(t[start:])
    if not isinstance(obj, dict):
        raise ValueError("the JSON value is not an object")
    return obj


def percentile(values: List[float], p: float) -> float:
    if not values:
        return float("nan")
    s = sorted(values)
    k = (len(s) - 1) * p / 100.0
    lo, hi = math.floor(k), math.ceil(k)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def set_f1(pred, gold) -> float:
    p, g = set(pred), set(gold)
    if not p and not g:
        return 1.0
    tp = len(p & g)
    if tp == 0:
        return 0.0
    prec, rec = tp / len(p), tp / len(g)
    return 2 * prec * rec / (prec + rec)


def _norm(s: Optional[str]) -> Optional[str]:
    return None if s is None else re.sub(r"\s+", " ", s.strip().lower())


def _loans(items) -> List:
    return sorted((_norm(l["lender"]), int(l["missed_repayments"])) for l in items)


def score_extractor(pred: Dict, gold: Dict) -> Dict[str, float]:
    f = {
        "is_loan_application": float(pred["is_loan_application"] == gold["is_loan_application"]),
        "applicant_name": float(_norm(pred.get("applicant_name")) == _norm(gold.get("applicant_name"))),
        "product": float(pred.get("product") == gold.get("product")),
        "loan_amount_inr": float(pred.get("loan_amount_inr") == gold.get("loan_amount_inr")),
        "cibil_score": float(pred.get("cibil_score") == gold.get("cibil_score")),
        "active_loans": float(_loans(pred.get("active_loans", [])) == _loans(gold.get("active_loans", []))),
        "documents": float(set(pred.get("documents_submitted", [])) == set(gold.get("documents_submitted", []))),
    }
    out = {"field_exact_mean": sum(f.values()) / len(f),
           "documents_f1": set_f1(pred.get("documents_submitted", []), gold.get("documents_submitted", [])),
           "all_correct": float(all(v == 1.0 for v in f.values()))}
    out.update({"f_" + k: v for k, v in f.items()})
    return out


def score_risk(pred: Dict, gold: Dict) -> Dict[str, float]:
    a = {"total": float(pred["total_missed_repayments"] == gold["total_missed_repayments"]),
         "cibil_present": float(pred["cibil_present"] == gold["cibil_present"]),
         "risk_level": float(pred["risk_level"] == gold["risk_level"])}
    flags_f1 = set_f1(pred.get("flags", []), gold.get("flags", []))
    return {"flags_f1": flags_f1, "total_exact": a["total"], "risk_level_acc": a["risk_level"],
            "all_correct": float(all(v == 1.0 for v in a.values()) and flags_f1 == 1.0)}


def score_documents(pred: Dict, gold: Dict) -> Dict[str, float]:
    missing_f1 = set_f1(pred.get("missing", []), gold.get("missing", []))
    req = float(set(pred.get("required", [])) == set(gold.get("required", [])))
    comp = float(pred["complete"] == gold["complete"])
    return {"missing_f1": missing_f1, "required_exact": req, "complete_acc": comp,
            "all_correct": float(missing_f1 == 1.0 and req == 1.0 and comp == 1.0)}


_REASON_WORDS = {"MISSING_DOCUMENTS": ("document",), "CIBIL_MISSING": ("cibil",), "MISSED_REPAYMENTS_OVER_LIMIT": ("repayment", "missed")}


def score_decision(pred: Dict, gold: Dict) -> Dict[str, float]:
    dec = float(pred["decision"] == gold["decision"])
    rf1 = set_f1(pred.get("reasons", []), gold.get("reasons", []))
    s = pred.get("summary", "").lower()
    checks = [gold["decision"].lower() in s]
    for r in gold.get("reasons", []):
        checks.append(any(w in s for w in _REASON_WORDS[r]))
    rubric = sum(checks) / len(checks)
    return {"decision_acc": dec, "reasons_f1": rf1, "summary_rubric": rubric,
            "all_correct": float(dec == 1.0 and rf1 == 1.0 and rubric == 1.0)}


SCORERS = {"application_extractor": score_extractor, "risk_flagger": score_risk, "document_validator": score_documents,
           "decision_summariser": score_decision}
