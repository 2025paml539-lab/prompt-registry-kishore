### Results per prompt and model

| Prompt | Ver | Model | Schema valid, first pass | Schema valid, after repair | Task metric | All fields correct | Policy violations | p50 / p95 s | Tokens in / out | Est. cost USD |
|---|---|---|---|---|---|---|---|---|---|---|
| application_extractor | 1.0.0 | gpt-oss-20b | 100% | 100% | 0.99 (field exact (mean of 7)) | 95% | 0 | 0.8 / 2.9 | 2420 / 172 | 0.0095 |
| application_extractor | 1.0.0 | qwen3-8b | 100% | 100% | 0.99 (field exact (mean of 7)) | 90% | 0 | 1.4 / 1.9 | 2415 / 127 | 0.0 |
| application_extractor | 1.0.0 | deepseek-r1-14b | 100% | 100% | 1.00 (field exact (mean of 7)) | 100% | 0 | 6.9 / 8.8 | 2397 / 465 | 0.0 |
| risk_flagger | 1.0.0 | qwen3-8b | 95% | 100% | 1.00 (flags F1) | 100% | 0 | 0.5 / 0.7 | 1110 / 38 | 0.0 |
| risk_flagger | 1.0.0 | deepseek-r1-14b | 100% | 100% | 1.00 (flags F1) | 100% | 0 | 4.7 / 5.3 | 1092 / 333 | 0.0 |
| risk_flagger | 1.1.0 | gpt-oss-20b | 100% | 100% | 1.00 (flags F1) | 100% | 0 | 0.7 / 1.2 | 1794 / 58 | 0.0062 |
| risk_flagger | 1.1.0 | qwen3-8b | 100% | 100% | 1.00 (flags F1) | 100% | 0 | 0.5 / 0.7 | 1765 / 39 | 0.0 |
| risk_flagger | 1.1.0 | deepseek-r1-14b | 100% | 100% | 1.00 (flags F1) | 100% | 0 | 5.1 / 5.9 | 1747 / 343 | 0.0 |
| document_validator | 1.0.0 | gpt-oss-20b | 100% | 100% | 1.00 (missing-docs F1) | 100% | 0 | 0.7 / 2.2 | 1390 / 70 | 0.005 |
| document_validator | 1.0.0 | qwen3-8b | 100% | 100% | 1.00 (missing-docs F1) | 100% | 0 | 0.7 / 0.9 | 1332 / 66 | 0.0 |
| document_validator | 1.0.0 | deepseek-r1-14b | 100% | 100% | 1.00 (missing-docs F1) | 100% | 0 | 5.0 / 5.7 | 1314 / 334 | 0.0 |
| decision_summariser | 1.0.0 | gpt-oss-20b | 100% | 100% | 1.00 (decision accuracy) | 100% | 0 | 0.8 / 0.9 | 2255 / 97 | 0.0079 |
| decision_summariser | 1.0.0 | qwen3-8b | 100% | 100% | 1.00 (decision accuracy) | 100% | 0 | 0.9 / 1.2 | 2213 / 80 | 0.0 |
| decision_summariser | 1.0.0 | deepseek-r1-14b | 100% | 100% | 1.00 (decision accuracy) | 100% | 0 | 5.2 / 7.1 | 2195 / 358 | 0.0 |

### First-pass failures by category (all prompts)

| Model | Calls | JSON parse | Schema structure | Business rule | API error | Policy violations in valid outputs |
|---|---|---|---|---|---|---|
| gpt-oss-20b | 77 | 0 | 0 | 0 | 0 | 0 |
| qwen3-8b | 96 | 0 | 0 | 1 | 0 | 0 |
| deepseek-r1-14b | 96 | 0 | 0 | 0 | 0 | 0 |

### risk_flagger version comparison (1.0.0 against 1.1.0)

| Model | Version | Valid first pass | Valid after repair | Flags F1 | Total exact | All correct | Policy violations |
|---|---|---|---|---|---|---|---|
| qwen3-8b | 1.0.0 | 95% | 100% | 1.00 | 100% | 100% | 0 |
| deepseek-r1-14b | 1.0.0 | 100% | 100% | 1.00 | 100% | 100% | 0 |
| gpt-oss-20b | 1.1.0 | 100% | 100% | 1.00 | 100% | 100% | 0 |
| qwen3-8b | 1.1.0 | 100% | 100% | 1.00 | 100% | 100% | 0 |
| deepseek-r1-14b | 1.1.0 | 100% | 100% | 1.00 | 100% | 100% | 0 |

### Repeatability: qwen3-8b, two runs with identical settings

| Prompt | Ver | Cases | All-correct, run 1 / run 2 | Identical output in both runs |
|---|---|---|---|---|
| application_extractor | 1.0.0 | 20 | 18 / 18 | 20 of 20 |
| risk_flagger | 1.0.0 | 19 | 19 / 19 | 19 of 19 |
| risk_flagger | 1.1.0 | 19 | 19 / 19 | 19 of 19 |
| document_validator | 1.0.0 | 19 | 19 / 19 | 19 of 19 |
| decision_summariser | 1.0.0 | 19 | 19 / 19 | 19 of 19 |

### Cases that were not fully correct (per-case logs hold the raw answers)

| Model | Prompt | Case | Category | What went wrong |
|---|---|---|---|---|
| gpt-oss-20b | application_extractor@1.0.0 | G18 | long_input | fields differ from gold |
| qwen3-8b | application_extractor@1.0.0 | G18 | long_input | fields differ from gold |
| qwen3-8b | application_extractor@1.0.0 | G20 | unit_conversion | fields differ from gold |

### Run record (as reported by the servers)

| Model | Model id | Provider | Quantisation | Parameters | Hardware | Date |
|---|---|---|---|---|---|---|
| qwen3-8b | qwen3:8b | Ollama (self-hosted) | Q4_K_M | 8.2B | BITS lab notebook, NVIDIA A100-SXM4-80GB | 2026-12-05 |
| deepseek-r1-14b | deepseek-r1:14b | Ollama (self-hosted) | Q4_K_M | 14.8B | BITS lab notebook, NVIDIA A100-SXM4-80GB | 2026-12-05 |
| gpt-oss-20b | openai/gpt-oss-20b | Groq (hosted open-weight endpoint) | Groq TruePoint Numerics (reduced precision only where accuracy is unaffected, per the provider's model page) |  | Groq LPU hosted inference | 2026-12-05 |
