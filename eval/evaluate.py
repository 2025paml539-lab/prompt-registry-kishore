"""Evaluate the prompt registry on the golden set. One command reproduces everything:

    python evaluate.py --model qwen3-8b --prompt all --prompt-version latest --repair
    python evaluate.py --model all --prompt all --all-versions --repair
    python evaluate.py --check-golden                       # golden set against schemas and policy, no model call

Each prompt is scored on its own: the input of prompt N is built from the GOLD output of prompt N-1, so one prompt's
mistake cannot change the next prompt's score. Output per (model, prompt, version): a per-case log
eval/results/<model>/<prompt>@<version>.jsonl and a row in eval/results/summary.csv.
An output is VALID when it parses as JSON and passes the Pydantic output model (types, constraints and the business-rule
validators). First-pass validity is reported separately from validity after ONE repair re-prompt (--repair).
A valid output that still contradicts the policy for its own input is counted in policy_violations.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import yaml
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import policy  # noqa: E402
from eval.llm import ApiError, make_client, strip_think  # noqa: E402
from eval.metrics import SCORERS, extract_json, percentile  # noqa: E402
from registry import Registry  # noqa: E402
from schemas.loan import CROSS_CHECKS, INPUT_MODELS, OUTPUT_MODELS  # noqa: E402

PROMPT_ORDER = ["application_extractor", "risk_flagger", "document_validator", "decision_summariser"]
RESULTS = ROOT / "eval" / "results"


def load_golden(path: Optional[Path] = None) -> List[Dict]:
    p = path or ROOT / "data" / "golden_set.jsonl"
    return [json.loads(l) for l in p.read_text(encoding="utf-8").splitlines() if l.strip()]


def stage_input(prompt_id: str, case: Dict) -> Optional[Dict]:
    """Input of one prompt for one case, built from gold outputs. None when the prompt does not apply to the case."""
    e = case["expected"]
    if prompt_id == "application_extractor":
        return {"application_text": case["application_text"]}
    if "risk_flagger" not in e:                       # the text is not a loan application: only the extractor is scored
        return None
    if prompt_id in ("risk_flagger", "document_validator"):
        return {"extraction": e["application_extractor"]}
    return {"extraction": e["application_extractor"], "risk": e["risk_flagger"], "document_check": e["document_validator"]}


def gold_for(prompt_id: str, case: Dict) -> Dict:
    return case["expected"][prompt_id]


def classify_error(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "business_rule" if any(e["type"] == "value_error" for e in exc.errors()) else "schema_structure"
    return "json_parse"


def error_text(exc: Exception) -> str:
    if isinstance(exc, ValidationError):
        return "; ".join(f"{'.'.join(str(x) for x in e['loc']) or 'output'}: {e['msg']}" for e in exc.errors())[:600]
    return str(exc)[:300]


def parse_and_validate(prompt_id: str, text: str):
    obj = extract_json(text)
    model = OUTPUT_MODELS[prompt_id].model_validate(obj)
    return model.model_dump(mode="json")


def run_case(client, reg: Registry, model_name: str, prompt_id: str, version: str, case: Dict, repair: bool) -> Dict:
    inp = stage_input(prompt_id, case)
    rendered = reg.render(prompt_id, version, model=model_name, **inp)
    rec: Dict[str, Any] = {"case": case["id"], "category": case["category"], "difficulty": case["difficulty"], "edge": case["edge"],
                           "model": model_name, "prompt": prompt_id, "version": version, "repair_used": False}
    variant = rendered.params
    try:
        res = client.chat(rendered.messages, variant)
    except ApiError as e:
        rec.update(error_type="api", error=str(e)[:300], valid_first_pass=False, valid_final=False)
        return rec
    text = strip_think(res.text) if variant.get("strip_think_tags") else res.text
    rec.update(latency_s=round(res.latency_s, 3), tokens_in=res.tokens_in, tokens_out=res.tokens_out, raw_first=text[:4000])
    parsed, err = None, None
    try:
        parsed = parse_and_validate(prompt_id, text)
    except (ValueError, ValidationError) as e:
        err = e
    rec["valid_first_pass"] = err is None
    if err is not None:
        rec["error_type"], rec["error"] = classify_error(err), error_text(err)
        if repair:                                    # one re-prompt with the validation error, reported separately
            rec["repair_used"] = True
            msgs = rendered.messages + [{"role": "assistant", "content": text},
                                        {"role": "user", "content": "Your reply failed validation: %s\nReturn the corrected JSON object only, with no other text." % rec["error"]}]
            try:
                r2 = client.chat(msgs, variant)
                t2 = strip_think(r2.text) if variant.get("strip_think_tags") else r2.text
                rec.update(repair_latency_s=round(r2.latency_s, 3), repair_tokens_in=r2.tokens_in, repair_tokens_out=r2.tokens_out, raw_repair=t2[:4000])
                parsed = parse_and_validate(prompt_id, t2)
            except ApiError as e:
                rec["repair_error"] = str(e)[:200]
            except (ValueError, ValidationError) as e:
                rec["repair_error"] = error_text(e)
    rec["valid_final"] = parsed is not None
    rec["output"] = parsed
    if parsed is not None:
        cross = CROSS_CHECKS[prompt_id]
        viol = cross(inp, parsed) if cross else []
        rec["policy_violations"] = viol
        rec["scores"] = SCORERS[prompt_id](parsed, gold_for(prompt_id, case))
    else:
        rec["policy_violations"] = []
    return rec


def summarise(records: List[Dict], model_cfg: dict) -> Dict:
    n = len(records)
    first = [r for r in records if r.get("valid_first_pass")]
    final = [r for r in records if r.get("valid_final")]
    errs = {k: sum(1 for r in records if r.get("error_type") == k) for k in ("json_parse", "schema_structure", "business_rule", "api")}
    row: Dict[str, Any] = {"n": n, "valid_first_pass": round(len(first) / n, 3), "valid_after_repair": round(len(final) / n, 3),
                           "err_json_parse": errs["json_parse"], "err_schema_structure": errs["schema_structure"],
                           "err_business_rule": errs["business_rule"], "err_api": errs["api"]}
    keys: List[str] = []
    for r in records:
        for k in r.get("scores", {}):
            if k not in keys and not k.startswith("f_"):
                keys.append(k)
    for k in keys:
        vals = [r["scores"][k] if r.get("valid_final") else 0.0 for r in records]
        row[k] = round(sum(vals) / n, 3)
    row["policy_violations"] = sum(len(r.get("policy_violations", [])) for r in records)
    lat = [r["latency_s"] for r in records if "latency_s" in r]
    row["latency_p50_s"] = round(percentile(lat, 50), 2) if lat else ""
    row["latency_p95_s"] = round(percentile(lat, 95), 2) if lat else ""
    ti = [r["tokens_in"] for r in records if "tokens_in" in r]
    to = [r["tokens_out"] for r in records if "tokens_out" in r]
    row["tokens_in_mean"] = round(sum(ti) / len(ti), 1) if ti else ""
    row["tokens_out_mean"] = round(sum(to) / len(to), 1) if to else ""
    price = model_cfg.get("price_per_mtok") or {}
    if ti and price.get("input") is not None and price.get("output") is not None:
        cost = sum(r.get("tokens_in", 0) + r.get("repair_tokens_in", 0) for r in records) * price["input"] / 1e6 \
            + sum(r.get("tokens_out", 0) + r.get("repair_tokens_out", 0) for r in records) * price["output"] / 1e6
        row["est_cost_usd"] = round(cost, 4)
    else:
        row["est_cost_usd"] = "n/a"
    return row


def update_summary(rows: List[Dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: List[Dict] = []
    if path.exists():
        existing = list(csv.DictReader(path.open(encoding="utf-8")))
    key = lambda r: (r["model"], r["prompt"], r["version"])
    merged = {key(r): r for r in existing}
    for r in rows:
        merged[key(r)] = r
    cols: List[str] = []
    for r in merged.values():
        for k in r:
            if k not in cols:
                cols.append(k)
    lead = ["model", "prompt", "version", "repair_enabled"]
    cols = lead + [c for c in cols if c not in lead]
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for k in sorted(merged):
            w.writerow(merged[k])


def check_golden() -> int:
    cases = load_golden()
    problems: List[str] = []
    ids = [c["id"] for c in cases]
    if len(cases) < 20:
        problems.append(f"only {len(cases)} cases, 20 are required")
    if len(set(ids)) != len(ids):
        problems.append("duplicate case ids")
    edge = sum(1 for c in cases if c["edge"])
    if edge < 4:
        problems.append(f"only {edge} edge or adversarial cases, 4 are required")
    for c in cases:
        for pid in PROMPT_ORDER:
            if pid not in c["expected"]:
                continue
            try:
                OUTPUT_MODELS[pid].model_validate({k: v for k, v in c["expected"][pid].items()} if pid != "decision_summariser"
                                                  else {**c["expected"][pid], "summary": "x" * 40})
                inp = stage_input(pid, c)
                INPUT_MODELS[pid].model_validate(inp)
                cross = CROSS_CHECKS[pid]
                if cross:
                    out = c["expected"][pid] if pid != "decision_summariser" else {**c["expected"][pid]}
                    problems += [f"{c['id']} {pid}: {m}" for m in cross(inp, out)]
            except ValidationError as e:
                problems.append(f"{c['id']} {pid}: {error_text(e)}")
    dec = [c["expected"].get("decision_summariser", {}).get("decision") for c in cases]
    print(f"golden set: {len(cases)} cases, {edge} edge or adversarial, APPROVED {dec.count('APPROVED')}, "
          f"REJECTED {dec.count('REJECTED')}, not an application {dec.count(None)}")
    diffs = {}
    for c in cases:
        diffs[c["difficulty"]] = diffs.get(c["difficulty"], 0) + 1
    print("difficulty:", diffs)
    if problems:
        print("PROBLEMS:")
        for p in problems:
            print(" -", p)
        return 1
    print("golden set is valid against the schemas and the policy")
    return 0


def evaluate_model(model_name: str, cfg: dict, prompts: List[str], versions: str, repair: bool, cases: List[Dict],
                   out_dir: Path, client=None, reg: Optional[Registry] = None, log: Callable[[str], None] = print) -> List[Dict]:
    reg = reg or Registry()
    client = client or make_client(model_name, cfg)
    mcfg = cfg["models"][model_name]
    rows = []
    for pid in prompts:
        vers = reg.versions(pid) if versions == "all" else [reg.latest(pid) if versions == "latest" else versions]
        for v in vers:
            records = []
            for c in cases:
                if stage_input(pid, c) is None:
                    continue
                rec = run_case(client, reg, model_name, pid, v, c, repair)
                records.append(rec)
                log(f"  {model_name} {pid}@{v} {c['id']}: " + ("valid" if rec.get("valid_final") else rec.get("error_type", "invalid")))
            mdir = out_dir / model_name
            mdir.mkdir(parents=True, exist_ok=True)
            (mdir / f"{pid}@{v}.jsonl").write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n", encoding="utf-8")
            row = {"model": model_name, "prompt": pid, "version": v, "repair_enabled": repair, **summarise(records, mcfg)}
            rows.append(row)
            log(f"{model_name} {pid}@{v}: valid first pass {row['valid_first_pass']}, after repair {row['valid_after_repair']}, "
                f"all_correct {row.get('all_correct')}, policy violations {row['policy_violations']}")
    return rows


def write_run_metadata(model_name: str, cfg: dict, client, out_dir: Path, args) -> None:
    p = out_dir / "run_metadata.json"
    meta = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
    m = cfg["models"][model_name]
    entry = {"model_id": m["model_id"], "provider": m["provider"], "hardware": m["hardware"], "quantisation_declared": m["quantisation"],
             "seed": cfg["defaults"]["seed"], "temperature": 0.0, "repair": args.repair, "date": dt.date.today().isoformat(),
             "prompt_version_arg": "all" if args.all_versions else args.prompt_version, "cases": args.limit or "all"}
    if hasattr(client, "describe"):
        entry["ollama_reports"] = client.describe()
    meta[model_name] = entry
    p.write_text(json.dumps(meta, indent=2), encoding="utf-8")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="all", help="a model name from models/config.yaml, or all")
    ap.add_argument("--prompt", default="all", help="a prompt id, or all")
    ap.add_argument("--prompt-version", default="latest", help="semver, latest or all")
    ap.add_argument("--all-versions", action="store_true", help="same as --prompt-version all")
    ap.add_argument("--repair", action="store_true", help="one repair re-prompt on an invalid first answer (reported separately)")
    ap.add_argument("--limit", type=int, default=0, help="only the first N golden cases (smoke run)")
    ap.add_argument("--config", default=str(ROOT / "models" / "config.yaml"))
    ap.add_argument("--out", default=str(RESULTS))
    ap.add_argument("--check-golden", action="store_true")
    a = ap.parse_args(argv)
    if a.check_golden:
        return check_golden()
    cfg = yaml.safe_load(Path(a.config).read_text(encoding="utf-8"))
    models = list(cfg["models"]) if a.model == "all" else [a.model]
    prompts = PROMPT_ORDER if a.prompt == "all" else [a.prompt]
    versions = "all" if a.all_versions else a.prompt_version
    cases = load_golden()[: a.limit or None]
    out_dir = Path(a.out)
    rc = 0
    for m in models:
        print(f"== {m}")
        try:
            client = make_client(m, cfg)
        except ApiError as e:
            print(f"skipped {m}: {e}")
            rc = 2
            continue
        rows = evaluate_model(m, cfg, prompts, versions, a.repair, cases, out_dir, client=client)
        update_summary(rows, out_dir / "summary.csv")
        write_run_metadata(m, cfg, client, out_dir, a)
    return rc


if __name__ == "__main__":
    sys.exit(main())
