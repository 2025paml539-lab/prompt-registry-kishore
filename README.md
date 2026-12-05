# Versioned prompt registry: home loan and mortgage loan application check
**PCAM ZG516 Applied Generative AI, Assignment 2, Part B (individual). Nandhaluru Kishore, 2025paml539.**

A small, production-shaped prompt registry for one process in lending: deciding whether a home loan or mortgage loan
application meets the lending policy. A free-text application goes through four chained prompts, each with versioned YAML,
Pydantic v2 input and output schemas and a business-rule validator, and the registry is evaluated on a golden set on three
open-weight models.

The policy has three conditions (`data/policy.yaml`): **R1** all mandatory documents of the product are present, **R2** a CIBIL
score is present, **R3** the applicant has not missed repayments more than 10 times in total over the active loans. The decision
is **APPROVED** only when all three hold, otherwise **REJECTED**.

```
application text -> application_extractor -> risk_flagger [2 versions] -> document_validator -> decision_summariser
                    extraction               R2 and R3 flags              R1 missing documents    APPROVED or REJECTED + summary
```

## Layout
```
registry/prompts/<id>/<semver>.yaml   one file per prompt version (id, version, owner, description, task_type, input_schema,
                                      output_schema, system, rules, instruction, few_shots, output_contract, template,
                                      model_variants, default_params, changelog, created_at)
registry/registry.py                  Registry.list / versions / latest / get / render / static_text
schemas/loan.py                       Pydantic v2 input and output models and the business-rule validators
policy.py, data/policy.yaml           the three rules, as data and as the reference implementation
data/cases.py, build_golden.py        the 20 cases and the script that derives their gold outputs from the policy
data/golden_set.jsonl                 20 cases (difficulty and category tags, 8 edge or adversarial)
data/DATA_STATEMENT.md                data handling statement
eval/evaluate.py, metrics.py, llm.py  harness, metrics, clients
eval/results/                         qwen3-8b and deepseek-r1-14b, every prompt version: per-case logs, summary.csv, run_metadata.json
eval/results_run2/                    qwen3-8b again with identical settings (repeatability)
eval/results_gptoss/                  gpt-oss-20b on Groq, latest version of each prompt
models/config.yaml                    provider, model id, quantisation and hardware of each model
token_count.py                        proves the 4,000 total and the 500-per-prompt rules
tests/                                offline tests with a fake model (no network, no GPU)
report.pdf                            Part B report (6 pages); sources and generator in report/ (make_tables.py, build_report.py)
```

## Setup
```
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt        # Linux: source .venv/bin/activate
setx GROQ_API_KEY "<your own key>"                              # gpt-oss-20b is served by Groq; Linux: export GROQ_API_KEY=...
```
Qwen3 8B and DeepSeek-R1 14B run in Ollama (`ollama pull qwen3:8b`, `ollama pull deepseek-r1:14b`). Their server address is
`base_url` in `models/config.yaml` (default `http://localhost:11434`).

## Reproduce the evaluation (one command)
```
python evaluate.py --model <gpt-oss-20b | qwen3-8b | deepseek-r1-14b | all> --prompt <id | all> --prompt-version <semver | latest | all> [--repair]
python evaluate.py --model all --prompt all --all-versions --repair      # everything in the report
python evaluate.py --check-golden                                         # golden set against schemas and policy, no model call
python token_count.py --all                                               # tokens per prompt (Qwen3 tokenizer)
python -m unittest discover -s tests -t .                                 # offline tests, fake model
```
Temperature is 0 and the request seed is 7. Hosted providers do not promise identical output on a rerun, so a rerun can
differ on a few cases. Per-case logs keep the raw first answer, the error text and the repaired answer of every failure.
`--repair` allows ONE re-prompt with the validation error; first-pass validity and validity after repair are reported in
separate columns of `eval/results/summary.csv`.

## Registry API
```python
from registry import Registry
reg = Registry()
reg.list()                                         # [(prompt_id, [versions])]
spec = reg.get("risk_flagger", version="1.1.0")    # latest when the version is omitted
r = reg.render("risk_flagger", "1.1.0", model="qwen3-8b", extraction={...})
r.messages, r.params, r.variant                    # chat messages, merged parameters, the model variant used
```
`render` validates the input with the prompt's input schema before anything is sent. Model-specific changes (thinking mode,
reasoning effort, token limits, removing think tags) live in each prompt's `model_variants`, not in code.

## Business-rule validators
| Model | Rule it encodes |
|---|---|
| `RiskOutput` | MISSED_REPAYMENTS_OVER_LIMIT exactly when the total is above 10 (R3); CIBIL_MISSING exactly when no score (R2); HIGH exactly when a flag is raised |
| `DocumentCheckOutput` | complete exactly when nothing is missing (R1); missing is a subset of required |
| `DecisionOutput` | APPROVED carries no reason; REJECTED carries at least one |
| `ApplicationExtraction` | an application must name its product; a non-application has every other field empty; CIBIL between 300 and 900 |

A check that needs the input as well (for example, that the total really is the sum of the loans) is applied by
`check_*_against_input` and reported as `policy_violations`.

## Declaration of AI-assistant use
An AI coding assistant was used throughout this part. It wrote the registry code, the Pydantic schemas, the evaluation
harness, the metrics, the token counter and the tests, and it drafted the text of the four prompts, the 20 golden cases and the
report from the lending rules that I stated. I chose the use case (from my role as manager of home loan and mortgage loan
products) and stated the rules R1 to R3, the decision outcomes and the "more than 10 times" condition; I chose the models,
ran the evaluations and checked the reported numbers against the files in `eval/results/`. The document lists per product
and the way the 10 is counted are listed as exercise choices in `data/policy.yaml`. Every number in the report comes from
`eval/results/`.
