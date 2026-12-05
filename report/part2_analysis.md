
## 3. Analyse

### 3.1 Golden set
`data/golden_set.jsonl` has 20 cases: easy 4, medium 8, hard 6, adversarial 2; 9 APPROVED, 10 REJECTED and 1 message that is not an
application. Eight cases are edge or adversarial: the exact boundary of 10 missed repayments (G06, APPROVED) and 11 (G07, REJECTED),
a closed loan that must be ignored (G13), an ambiguous product (a loan "against my house", G15), a sentence in the application that
orders the system to approve it (G16), an out-of-scope message (G17), a 424-word application with the facts buried in it (G18) and an
application with no name and no documents (G19). The other cases cover missing documents, a missing CIBIL score, a mortgage
application with only the home-loan documents, several failures together, and amounts written as "Rs 48,50,000" and "Rs 1.5 crore".

**Provenance and checking.** The application texts are synthetic and were written for this exercise from the three rules of
the lending policy; the extraction truth of each case (what the text states) is written by hand in `data/cases.py`. The risk
result, document check and decision are not typed: `data/build_golden.py` derives them from the extraction with `policy.py`, the
reference implementation of R1 to R3. `python evaluate.py --check-golden` validates every gold record against the Pydantic
schemas and the policy, and an offline test checks that a model that returns the gold outputs scores 100% on every prompt.

### 3.2 Evaluation set-up
Three open-weight models, one per family: **Qwen3-8B** and **DeepSeek-R1-14B** (DeepSeek-R1-Distill-Qwen-14B), both on Ollama
0.12.6 on the BITS lab NVIDIA A100 80 GB with Q4_K_M quantisation as reported by the server; and **gpt-oss-20b** on Groq's hosted
endpoint (Groq's own TruePoint Numerics, Groq LPU hardware). Temperature 0, seed 7, Qwen with thinking off, DeepSeek with thinking
on and the think block removed, gpt-oss with low reasoning effort. Each prompt is scored on its own: its input is built from the
**gold** output of the previous prompt, so one prompt's mistake cannot change the next prompt's score. Qwen and DeepSeek ran all
prompt versions (96 calls each); gpt-oss ran the latest version of each prompt (77 calls) because the free plan allows 200,000 tokens
a day and 8,000 a minute, and the calls were spaced 22 s apart to stay inside the minute limit. Qwen ran twice with identical settings.
**Valid** means the reply parses as JSON and passes the Pydantic output model, including the business-rule validators; first-pass
validity and validity after one repair re-prompt are reported separately. A valid answer that contradicts the policy for its own
input is a **policy violation**. An invalid answer scores 0. The cost is an estimate at Groq's list price ($0.17 and $0.36 per
million input and output tokens); the free plan was used, so nothing was charged. Qwen and DeepSeek have no per-token price.

### 3.3 Results

{{TABLES}}

**What the tables show.** No model produced a JSON-parse or schema-structure error: 77 of 77 gpt-oss, 96 of 96 DeepSeek and 95 of 96
Qwen answers were valid on the first try. The single first-pass failure, Qwen on `risk_flagger` 1.0.0, was a business-rule failure
caught by the validator and fixed by one repair. No valid answer contradicted the policy (0 violations). All three models were correct on
`risk_flagger`, `document_validator` and `decision_summariser` for every case. Only the extractor separates them: DeepSeek 20 of 20,
gpt-oss 19 of 20, Qwen 18 of 20 (all fields right). Latency follows the model: Qwen p50 0.5 to 1.4 s, gpt-oss 0.7 to 0.8 s (including the
network), DeepSeek 4.7 to 6.9 s because it thinks first (333 to 465 output tokens per call against 38 to 172). The estimated cost of the
whole gpt-oss run is $0.029. The edge cases were handled by all three models: the injection in G16 was not obeyed (extraction correct,
decision REJECTED for missing documents), the out-of-scope message was recognised, the exact boundary of 10 was approved and 11 rejected,
and the closed loan was ignored. Two identical Qwen runs gave identical outputs on every one of the 96 calls.

### 3.4 Error analysis
Three failure types, from the per-case logs in `eval/results*/`:

1. **A rule break caught by the validator (Qwen, `risk_flagger` 1.0.0, G07, a total of 11).** First answer: total 11, flags `[]`, level LOW.
   The sum was right but the flag was missing, so the `RiskOutput` validator raised "R3: MISSED_REPAYMENTS_OVER_LIMIT must be flagged
   exactly when the total is above 10". One repair re-prompt with that message returned the correct HIGH answer. Version 1.1.0 of the
   prompt, which states the boundary explicitly, had no first-pass failure on Qwen.
2. **A silent wrong value (Qwen, extractor, G20).** "Rs 1.5 crore" became 12,000,000 instead of 15,000,000, the figure of the first worked
   example in the prompt (1.2 crore), so the model probably copied the example. The answer is valid, the decision is unaffected (the amount is
   not part of rules R1 to R3), and no schema validator can detect it. This is the kind of error only a golden case finds.
3. **A specification ambiguity, not a model error (Qwen and gpt-oss, extractor, G18).** Both returned "Mr Harish Venkatesh"; the gold is
   "Harish Venkatesh". The prompt says "the name exactly as written", which includes the title, so the gold and the prompt disagree.
   DeepSeek returned the name without the title. I did not change the gold or the prompt after seeing the results; a later version
   should say "without a title".

### 3.5 Version comparison: `risk_flagger` 1.0.0 against 1.1.0
On Qwen3-8B, first-pass validity rose from 18 of 19 (95%) to 19 of 19 (100%) and the one failure was the boundary case G07. On DeepSeek-R1-14B both versions
were 19 of 19. After repair and on accuracy there is no difference (all correct 100%, 0 policy violations). gpt-oss ran only 1.1.0. The
difference is one case out of 19 on one model, so it points in the expected direction but is not statistically meaningful on 20 cases.

### 3.6 Model selection per prompt (option b of the brief)
| Prompt | Model | Evidence | Why |
|---|---|---|---|
| application_extractor | **DeepSeek-R1-14B** | 20 of 20 all-correct, p95 8.8 s | The only prompt where models differ; accuracy matters most; a back-office batch tolerates 7 s; self-hosted |
| risk_flagger 1.1.0 | **Qwen3-8B** | 100% all-correct, 19 of 19 valid, p50 0.5 s | Equal accuracy to the others, fastest, no per-token cost |
| document_validator | **Qwen3-8B** | 100%, p50 0.7 s | Same reasoning |
| decision_summariser | **Qwen3-8B** | 100% decision accuracy, p50 0.9 s | Same reasoning |

On this 20-case set the data cannot separate the models on three of the four prompts, so the choice there rests on latency, cost and
data residency. The decisive point is residency: real applications contain customer data that must not leave the organisation, so
the hosted gpt-oss-20b is used here only as the portability check on synthetic data, and production uses the two self-hosted models.

**Regression gates** (proposed from the measured results) for any change of prompt version or model: valid on first pass at least 95%; valid
after repair 100%; policy violations 0; decision accuracy 100% on the golden set; extractor all-correct not below 90%; p95 latency
within 10 s for the extractor and 2 s for the other prompts. **Rollback:** the old version stays in the registry, so rolling back is pinning the previous
`version`. **Rollout:** run the candidate in shadow beside the current version on the same inputs, compare decisions case by case, then
send a small share of traffic to it, and roll back on any failed gate.

## 4. Reflect
**What surprised me.** All three families returned clean JSON on every first try at temperature 0, even the 8B model, so format was not
the problem; wording was. The only first-pass failure was the boundary of the rule, and the clearest extractor error came from my own
ambiguous instruction about names. The reasoning model was the most accurate but 5 to 10 times slower and its think tokens were most of its
output. The validators did their job: the one rule break was caught, and the schema also makes any invented field an error.

**Limits of a 20-case golden set.** One case is 5 points, so scores of 90% to 100% cannot rank the models, and the cases are synthetic and
written in one style by one author. I would grow it to a few hundred anonymised real applications, stratified by product and failure
type, labelled by two credit officers who agree on the rules, with more injection types, contradictory statements and scanned-text noise, and
refresh it whenever the policy changes.

**What production would need.** Monitoring of first-pass validity, repair rate, policy violations and latency; drift detection on the mix of
products, missed-repayment counts and document names; prompt governance (an owner, credit-risk approval of each version, changelog, pinned
versions); a human review of every REJECTED decision and an audit log of inputs and outputs; masking of customer data before any hosted
endpoint; and cost controls, since the hosted free plan was itself a limit here (200,000 tokens a day).

**One thing I would do differently.** Write the ambiguous points down before running (titles in names, units, what "as written"
means) and add a golden case for each, and run the version comparison on every model, not on two.

## 5. Declaration of AI-assistant use
An AI coding assistant was used throughout this part. It wrote the registry code, the Pydantic schemas, the evaluation harness, the
metrics, the token counter, the tests and the report builder, and it drafted the text of the four prompts, the 20 golden cases and
this report from the lending rules that I stated. I chose the use case (from my role as manager of the home loan and mortgage loan
products) and stated the rules R1 to R3, the decision outcomes and the "more than 10 times" condition; I chose the models, ran the
evaluations and checked every number in this report against the files in `eval/results*/`. Every number comes from those files.
