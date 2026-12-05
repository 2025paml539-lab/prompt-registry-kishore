"""Turn the evaluation result files into the tables of the report. Nothing is typed by hand: every number comes from
eval/results*/summary.csv and the per-case logs. Run:  python report/make_tables.py  ->  report/tables.md

Result folders (all produced by evaluate.py):
  eval/results/          qwen3-8b and deepseek-r1-14b, every prompt version, with repair
  eval/results_run2/     qwen3-8b again with identical settings (repeatability)
  eval/results_gptoss/   gpt-oss-20b on Groq, latest prompt versions
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path
from typing import Dict, List

ROOT = Path(__file__).resolve().parent.parent
MAIN, RUN2, GPT = ROOT / "eval" / "results", ROOT / "eval" / "results_run2", ROOT / "eval" / "results_gptoss"
TASK = {"application_extractor": ("field_exact_mean", "field exact (mean of 7)"), "risk_flagger": ("flags_f1", "flags F1"),
        "document_validator": ("missing_f1", "missing-docs F1"), "decision_summariser": ("decision_acc", "decision accuracy")}


def read(path: Path) -> List[Dict]:
    return list(csv.DictReader(path.open(encoding="utf-8"))) if path.exists() else []


def f(x, nd=2):
    try:
        return f"{float(x):.{nd}f}"
    except (TypeError, ValueError):
        return "n/a"


def pct(x):
    try:
        return f"{float(x) * 100:.0f}%"
    except (TypeError, ValueError):
        return "n/a"


def md(headers: List[str], rows: List[List[str]]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out) + "\n"


def load_cases(folder: Path, model: str, prompt: str, version: str) -> List[Dict]:
    p = folder / model / f"{prompt}@{version}.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()] if p.exists() else []


def main() -> int:
    rows = read(MAIN / "summary.csv") + read(GPT / "summary.csv")
    if not rows:
        print("no results found: run evaluate.py first")
        return 1
    order_m = {"gpt-oss-20b": 0, "qwen3-8b": 1, "deepseek-r1-14b": 2}
    order_p = {"application_extractor": 0, "risk_flagger": 1, "document_validator": 2, "decision_summariser": 3}
    rows.sort(key=lambda r: (order_p[r["prompt"]], r["version"], order_m.get(r["model"], 9)))
    out: List[str] = []

    # 1. results per prompt x model
    t = []
    for r in rows:
        key, label = TASK[r["prompt"]]
        t.append([r["prompt"], r["version"], r["model"], pct(r["valid_first_pass"]), pct(r["valid_after_repair"]),
                  f"{f(r.get(key))} ({label})", pct(r["all_correct"]), r["policy_violations"],
                  f"{f(r['latency_p50_s'], 1)} / {f(r['latency_p95_s'], 1)}", f"{f(r['tokens_in_mean'], 0)} / {f(r['tokens_out_mean'], 0)}",
                  r["est_cost_usd"]])
    out.append("### Results per prompt and model\n")
    out.append(md(["Prompt", "Ver", "Model", "Schema valid, first pass", "Schema valid, after repair", "Task metric", "All fields correct",
                   "Policy violations", "p50 / p95 s", "Tokens in / out", "Est. cost USD"], t))

    # 2. error categories
    e = []
    for model in order_m:
        sel = [r for r in rows if r["model"] == model]
        if sel:
            n = sum(int(r["n"]) for r in sel)
            e.append([model, n] + [sum(int(r[k]) for r in sel) for k in ("err_json_parse", "err_schema_structure", "err_business_rule", "err_api")]
                     + [sum(int(r["policy_violations"]) for r in sel)])
    out.append("### First-pass failures by category (all prompts)\n")
    out.append(md(["Model", "Calls", "JSON parse", "Schema structure", "Business rule", "API error", "Policy violations in valid outputs"], e))

    # 3. version comparison
    v = []
    for r in rows:
        if r["prompt"] == "risk_flagger":
            v.append([r["model"], r["version"], pct(r["valid_first_pass"]), pct(r["valid_after_repair"]), f(r["flags_f1"]), pct(r["total_exact"]), pct(r["all_correct"]), r["policy_violations"]])
    out.append("### risk_flagger version comparison (1.0.0 against 1.1.0)\n")
    out.append(md(["Model", "Version", "Valid first pass", "Valid after repair", "Flags F1", "Total exact", "All correct", "Policy violations"], v))

    # 4. repeatability of qwen3-8b between two identical runs
    rep = []
    for pid in order_p:
        for ver in sorted({r["version"] for r in rows if r["prompt"] == pid and r["model"] == "qwen3-8b"}):
            a, b = load_cases(MAIN, "qwen3-8b", pid, ver), load_cases(RUN2, "qwen3-8b", pid, ver)
            if a and b:
                same = sum(1 for x, y in zip(a, b) if json.dumps(x.get("output"), sort_keys=True) == json.dumps(y.get("output"), sort_keys=True))
                ok1 = sum(1 for x in a if x.get("scores", {}).get("all_correct") == 1.0)
                ok2 = sum(1 for y in b if y.get("scores", {}).get("all_correct") == 1.0)
                rep.append([pid, ver, len(a), f"{ok1} / {ok2}", f"{same} of {len(a)}"])
    if rep:
        out.append("### Repeatability: qwen3-8b, two runs with identical settings\n")
        out.append(md(["Prompt", "Ver", "Cases", "All-correct, run 1 / run 2", "Identical output in both runs"], rep))

    # 5. where the models fail: cases that were not all correct, per model
    fails = []
    for r in rows:
        folder = GPT if r["model"] == "gpt-oss-20b" else MAIN
        for c in load_cases(folder, r["model"], r["prompt"], r["version"]):
            if not c.get("valid_final") or c.get("scores", {}).get("all_correct") != 1.0 or c.get("policy_violations"):
                why = c.get("error", "") if not c.get("valid_final") else ("; ".join(c.get("policy_violations", [])) or "fields differ from gold")
                fails.append([r["model"], f"{r['prompt']}@{r['version']}", c["case"], c["category"], (why or "")[:140].replace("|", "/").replace("\n", " ")])
    out.append("### Cases that were not fully correct (per-case logs hold the raw answers)\n")
    out.append(md(["Model", "Prompt", "Case", "Category", "What went wrong"], fails) if fails else "None.\n")

    # 6. run records
    meta = {}
    for folder in (MAIN, GPT):
        p = folder / "run_metadata.json"
        if p.exists():
            meta.update(json.loads(p.read_text(encoding="utf-8")))
    m = [[k, v.get("model_id"), v.get("provider"), (v.get("ollama_reports") or {}).get("quantization_level") or v.get("quantisation_declared"),
          (v.get("ollama_reports") or {}).get("parameter_size", ""), v.get("hardware"), v.get("date")] for k, v in meta.items()]
    out.append("### Run record (as reported by the servers)\n")
    out.append(md(["Model", "Model id", "Provider", "Quantisation", "Parameters", "Hardware", "Date"], m))

    (ROOT / "report" / "tables.md").write_text("\n".join(out), encoding="utf-8")
    print("wrote report/tables.md:", len(rows), "result rows,", len(fails), "imperfect cases")
    return 0


if __name__ == "__main__":
    sys.exit(main())
