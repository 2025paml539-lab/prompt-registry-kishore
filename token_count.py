"""Count the tokens of every prompt version and prove the brief's size rules (4,000 in total, none below 500).

    python token_count.py                      # latest version of every prompt, Qwen3 tokenizer
    python token_count.py --all                # every version too
    python token_count.py --tokenizer /path/tokenizer.json

A prompt's tokens are its fixed part: system prompt, rules, instruction, few-shot examples, output contract and the JSON
schema of its output, rendered with an empty input. The tokenizer is the Qwen3 tokenizer (one of the target models),
loaded from Hugging Face the first time or from --tokenizer. Output is also written to data/prompt_token_counts.csv.
"""
import argparse
import csv
import sys
from pathlib import Path

from registry import Registry

ROOT = Path(__file__).resolve().parent


def load_tokenizer(path):
    from tokenizers import Tokenizer
    return Tokenizer.from_file(path) if path else Tokenizer.from_pretrained("Qwen/Qwen3-8B")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true", help="count every version, not only the latest")
    ap.add_argument("--tokenizer", default=None, help="path to a tokenizer.json (default: Qwen/Qwen3-8B from Hugging Face)")
    a = ap.parse_args()
    tok = load_tokenizer(a.tokenizer)
    reg = Registry()
    rows, latest_total, ok = [], 0, True
    for pid, versions in reg.list():
        for v in versions:
            n = len(tok.encode(reg.static_text(pid, v)).ids)
            is_latest = v == versions[-1]
            rows.append({"prompt_id": pid, "version": v, "latest": is_latest, "tokens": n})
            if is_latest:
                latest_total += n
            if n < 500:
                ok = False
    shown = rows if a.all else [r for r in rows if r["latest"]]
    print(f"{'prompt':24s} {'version':8s} tokens   (tokenizer: Qwen3-8B)")
    for r in shown:
        print(f"{r['prompt_id']:24s} {r['version']:8s} {r['tokens']:6d}")
    print(f"total of the latest versions: {latest_total}  (needs 4000)   smallest prompt version: {min(r['tokens'] for r in rows)}  (needs 500)")
    with (ROOT / "data" / "prompt_token_counts.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["prompt_id", "version", "latest", "tokens"])
        w.writeheader()
        w.writerows(rows)
    if latest_total < 4000 or not ok:
        print("FAILS the size rule")
        return 1
    print("meets the size rule")
    return 0


if __name__ == "__main__":
    sys.exit(main())
