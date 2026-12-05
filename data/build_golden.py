"""Write data/golden_set.jsonl from data/cases.py.

The extraction truth is typed by hand in cases.py. Everything downstream (risk result, document check, decision and
reasons) is derived here with policy.py, which implements the three rules of data/policy.yaml. Run:  python data/build_golden.py
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "data"))

import policy  # noqa: E402
from cases import CASES  # noqa: E402


def build():
    rows = []
    for c in CASES:
        e = c["ext"]
        expected = {"application_extractor": e}
        if e["is_loan_application"]:
            r, d, dec = policy.risk(e), policy.doc_check(e), policy.decide(e)
            expected["risk_flagger"] = r
            expected["document_validator"] = d
            expected["decision_summariser"] = dec
        rows.append({"id": c["id"], "category": c["category"], "difficulty": c["difficulty"], "edge": c["edge"],
                     "application_text": c["text"], "expected": expected})
    return rows


if __name__ == "__main__":
    rows = build()
    out = ROOT / "data" / "golden_set.jsonl"
    out.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")
    dec = [r["expected"].get("decision_summariser", {}).get("decision") for r in rows]
    print("wrote", out, "| cases", len(rows), "| edge", sum(r["edge"] for r in rows),
          "| APPROVED", dec.count("APPROVED"), "| REJECTED", dec.count("REJECTED"), "| not an application", dec.count(None))
