"""Build report.pdf (Part B report, at most 8 pages) from report/part1_static.md, report/tables.md (generated from the
result files by make_tables.py) and report/part2_analysis.md.  Needs: pip install markdown ; Chrome or Edge.

    python report/make_tables.py
    python report/build_report.py --chrome "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe"
"""
import argparse
import csv
import subprocess
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parent.parent
CSS = """
@page { size: A4; margin: 14mm 14mm; }
body { font-family: 'Segoe UI', Arial, sans-serif; font-size: 9.6pt; line-height: 1.36; color: #111; }
h1 { font-size: 16pt; margin: 0 0 4px; } h2 { font-size: 12.5pt; margin: 12px 0 4px; border-bottom: 1px solid #aaa; padding-bottom: 2px; }
h3 { font-size: 10.6pt; margin: 8px 0 3px; }
p { margin: 3px 0; } ul, ol { margin: 3px 0 3px 18px; padding: 0; } li { margin: 1px 0; }
table { border-collapse: collapse; margin: 5px 0; width: 100%; font-size: 8.2pt; }
th, td { border: 1px solid #999; padding: 2px 4px; text-align: left; vertical-align: top; } th { background: #eee; }
code { font-family: Consolas, monospace; font-size: 8.4pt; background: #f2f2f2; padding: 0 2px; }
tr, svg, img { page-break-inside: avoid; }
"""

FLOW = """<svg viewBox="0 0 900 150" width="100%" xmlns="http://www.w3.org/2000/svg" font-family="Segoe UI, Arial" font-size="12">
<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#333"/></marker></defs>
<rect x="5" y="40" width="110" height="60" rx="6" fill="#eef3fb" stroke="#1f3a68"/><text x="60" y="66" text-anchor="middle">Application</text><text x="60" y="82" text-anchor="middle">free text</text>
<rect x="150" y="40" width="140" height="60" rx="6" fill="#e8f5ec" stroke="#2f7d4f"/><text x="220" y="64" text-anchor="middle" font-weight="bold">application_extractor</text><text x="220" y="82" text-anchor="middle">extraction, 1.0.0</text>
<rect x="320" y="40" width="130" height="60" rx="6" fill="#e8f5ec" stroke="#2f7d4f"/><text x="385" y="64" text-anchor="middle" font-weight="bold">risk_flagger</text><text x="385" y="82" text-anchor="middle">classification, 1.0.0, 1.1.0</text>
<rect x="480" y="40" width="140" height="60" rx="6" fill="#e8f5ec" stroke="#2f7d4f"/><text x="550" y="64" text-anchor="middle" font-weight="bold">document_validator</text><text x="550" y="82" text-anchor="middle">validation, 1.0.0</text>
<rect x="650" y="40" width="140" height="60" rx="6" fill="#e8f5ec" stroke="#2f7d4f"/><text x="720" y="64" text-anchor="middle" font-weight="bold">decision_summariser</text><text x="720" y="82" text-anchor="middle">generation, 1.0.0</text>
<rect x="815" y="40" width="82" height="60" rx="6" fill="#fdf1e3" stroke="#9a5a14"/><text x="856" y="66" text-anchor="middle">APPROVED</text><text x="856" y="82" text-anchor="middle">or REJECTED</text>
<g stroke="#333" stroke-width="1.5" marker-end="url(#a)"><line x1="115" y1="70" x2="148" y2="70"/><line x1="290" y1="70" x2="318" y2="70"/><line x1="450" y1="70" x2="478" y2="70"/><line x1="620" y1="70" x2="648" y2="70"/><line x1="790" y1="70" x2="813" y2="70"/></g>
<text x="450" y="125" text-anchor="middle" fill="#444">After every prompt: parse JSON, validate with the Pydantic output model, one repair re-prompt on failure. Rules R1 to R3 come from data/policy.yaml.</text>
<text x="450" y="20" text-anchor="middle" fill="#444">The extraction feeds the next three prompts; the decision prompt also receives the risk result and the document check.</text>
</svg>"""


def inventory() -> str:
    rows = list(csv.DictReader((ROOT / "data" / "prompt_token_counts.csv").open(encoding="utf-8")))
    meta = {"application_extractor": ("extraction", "ExtractorInput", "ExtractorOutput"), "risk_flagger": ("classification", "RiskInput", "RiskOutput"),
            "document_validator": ("validation", "DocumentCheckInput", "DocumentCheckOutput"), "decision_summariser": ("generation", "DecisionInput", "DecisionOutput")}
    vers = {}
    for r in rows:
        vers.setdefault(r["prompt_id"], []).append(r)
    out = ["| Prompt id | Role | Versions: tokens | Tokens, latest | Input schema | Output schema |", "|---|---|---|---|---|---|"]
    total = 0
    for pid, rs in vers.items():
        latest = int(rs[-1]["tokens"])
        total += latest
        out.append(f"| {pid} | {meta[pid][0]} | " + ", ".join(f"{r['version']}: {r['tokens']}" for r in rs) + f" | {latest} | {meta[pid][1]} | {meta[pid][2]} |")
    out.append(f"| **Total, latest versions** | | | **{total}** | | |")
    return "\n".join(out) + "\n\nTokens are counted by `token_count.py` with the Qwen3-8B tokenizer on the fixed part of each prompt (system prompt, rules, instruction, few-shot examples, output contract and the output JSON schema, with an empty input). The smallest prompt version has " + str(min(int(r["tokens"]) for r in rows)) + " tokens."


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", required=True)
    ap.add_argument("--out", default=str(ROOT / "report.pdf"))
    a = ap.parse_args()
    text = (ROOT / "report" / "part1_static.md").read_text(encoding="utf-8")
    text = text.replace("{{INVENTORY}}", inventory()).replace("{{FLOW_DIAGRAM}}", "@@FLOW@@")
    p2 = ROOT / "report" / "part2_analysis.md"
    if p2.exists():
        tables = (ROOT / "report" / "tables.md").read_text(encoding="utf-8")
        text += "\n" + p2.read_text(encoding="utf-8").replace("{{TABLES}}", tables)
        for key in ("RESULTS", "ERRORS", "VERSIONS", "REPEAT", "FAILS", "RECORD"):
            pass
    body = markdown.markdown(text, extensions=["tables", "sane_lists"]).replace("<p>@@FLOW@@</p>", FLOW)
    html = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>{body}</body></html>"
    tmp = ROOT / "report" / "_build.html"
    tmp.write_text(html, encoding="utf-8")
    subprocess.run([a.chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={a.out}",
                    "--virtual-time-budget=20000", tmp.resolve().as_uri()], check=True, capture_output=True, timeout=180)
    tmp.unlink(missing_ok=True)
    try:
        import pymupdf
        print("wrote", a.out, "| pages:", len(pymupdf.open(a.out)))
    except ImportError:
        print("wrote", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
