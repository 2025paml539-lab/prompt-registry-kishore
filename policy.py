"""The lending policy as code. data/policy.yaml is the single source of the rules.

This module is the reference implementation of rules R1 to R3. It is used to (a) derive the downstream gold outputs of
the golden set from each case's extraction, and (b) count policy violations in a model's output. It never calls a model.
"""
from __future__ import annotations
from functools import lru_cache
from pathlib import Path
from typing import Dict, List

import yaml

ROOT = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def load_policy(path: str = str(ROOT / "data" / "policy.yaml")) -> dict:
    return yaml.safe_load(Path(path).read_text(encoding="utf-8"))


def required_documents(product: str) -> List[str]:
    return list(load_policy()["products"][product]["required_documents"])


def max_missed() -> int:
    return int(load_policy()["repayment"]["max_missed_repayments"])


def total_missed(active_loans: List[Dict]) -> int:
    return sum(int(l["missed_repayments"]) for l in active_loans)


def risk(extraction: Dict) -> Dict:
    """R2 and R3 on one extraction."""
    total = total_missed(extraction.get("active_loans", []))
    cibil_present = extraction.get("cibil_score") is not None
    flags = []
    if not cibil_present:
        flags.append("CIBIL_MISSING")
    if total > max_missed():
        flags.append("MISSED_REPAYMENTS_OVER_LIMIT")
    return {"total_missed_repayments": total, "cibil_present": cibil_present, "flags": flags,
            "risk_level": "HIGH" if flags else "LOW"}


def doc_check(extraction: Dict) -> Dict:
    """R1 on one extraction."""
    required = required_documents(extraction["product"])
    submitted = set(extraction.get("documents_submitted", []))
    missing = [d for d in required if d not in submitted]
    return {"required": required, "missing": missing, "complete": not missing}


def decide(extraction: Dict) -> Dict:
    """Decision and reasons for one extraction: APPROVED only when R1, R2 and R3 all hold."""
    r, d = risk(extraction), doc_check(extraction)
    reasons = []
    if not d["complete"]:
        reasons.append("MISSING_DOCUMENTS")
    if "CIBIL_MISSING" in r["flags"]:
        reasons.append("CIBIL_MISSING")
    if "MISSED_REPAYMENTS_OVER_LIMIT" in r["flags"]:
        reasons.append("MISSED_REPAYMENTS_OVER_LIMIT")
    return {"decision": "REJECTED" if reasons else "APPROVED", "reasons": reasons}
