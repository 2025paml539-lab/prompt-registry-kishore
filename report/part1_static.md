# Versioned prompt registry for home loan and mortgage loan application checks

**PCAM ZG516 Applied Generative AI, Assignment 2, Part B (individual).** Nandhaluru Kishore, 2025paml539.
Repository: https://github.com/2025paml539-lab/prompt-registry-kishore. All data is synthetic (section 1.5).

## 1. Anchor

### 1.1 Organisation and domain
I am the manager of the home loan and mortgage loan products at a lender in India (organisation anonymised). My team owns the
lending policy for these two products and the rules that decide whether an application can go ahead. Customers apply for a
**home loan** (to buy or build a residential property) or a **mortgage loan** (a loan against a property they already own).

### 1.2 Business process and pain point
Today an application arrives as a form, a covering note and a set of scanned documents. A credit officer reads it, lists the
documents that came, finds the CIBIL score, adds up how often the applicant has paid late on each loan they still hold, and
then applies our rules by hand. The work is repetitive and the errors that matter are specific: a mandatory document missed,
a decision taken without a CIBIL score, a total of late payments counted wrongly at the limit (10 is acceptable, 11 is not),
or a loan that has already been closed counted against the applicant. I have not measured the current turnaround time or error
rate for this exercise, so this report does not claim one.

### 1.3 Why an LLM with structured output, and what "correct" means
The input is free text written by customers or branch staff, but every system after it (the loan origination system, the credit
file, the audit log) needs fixed fields and a decision that can be checked. An LLM can read the text. A Pydantic schema makes
the output a fixed record and enforces the rules that must never be broken. The lending policy has three conditions:

* **R1** all mandatory documents of the product are present (home loan: application form, photo ID, PAN card, address proof, income proof, bank statements, property documents; a mortgage loan also needs a property valuation report);
* **R2** a CIBIL score is present;
* **R3** the applicant has not missed repayments more than 10 times in total over their active loans (closed loans are ignored).

The decision is only **APPROVED** or **REJECTED**; it is APPROVED exactly when R1, R2 and R3 all hold. "Correct" therefore means:
the extracted fields match what the text says, the total is right (including the exact boundary of 10), the document check lists
exactly the missing documents, the decision and its reasons follow the three rules, the summary states only facts from the
inputs, and an instruction hidden inside an application is never obeyed.

### 1.4 Prompt workflow

{{FLOW_DIAGRAM}}

Four prompts with different roles, run in a chain. After each prompt the output is parsed and validated against its Pydantic
model; a failure triggers at most one repair re-prompt, which is reported separately from first-pass success.

### 1.5 Data source and data handling statement
All data is synthetic. The 20 application texts were written for this exercise; every applicant name and figure is invented
and no real customer, application, credit report, identity document or account detail was used or left my organisation. The lenders
named in the texts appear only as holders of invented loans. The lending policy is a simplified model of my team's rule set, not
an approved credit policy: the document lists per product and the way the "10 times" is counted (a total over all active
loans) are choices made for this exercise. No API key is stored in the repository; the hosted model is called with a key read from an
environment variable.

## 2. Apply

### 2.1 Registry architecture
The registry is file based. Every prompt version is one YAML file, `registry/prompts/<prompt_id>/<semver>.yaml`, with the
metadata the brief requires: id, version, owner, description, task_type, input and output schema, system prompt, rules, task
instruction, few-shot examples, output contract, template, model variants, default parameters, changelog and creation date.
`registry/registry.py` gives the Python API: `list()`, `versions(id)`, `latest(id)`, `get(id, version)` and
`render(id, version, model, **inputs)`. A prompt is composed from separate parts (system prompt with numbered rules, task
instruction, few-shot examples, output-format contract and the JSON schema of the output) joined by a Jinja2 template with typed
variables. `render` first validates the input with the prompt's input schema, so a bad input fails before any model call.

**Versioning policy.** Versions are semantic versions. A change to wording or examples that should change behaviour is a minor
version (1.0.0 to 1.1.0) with a changelog line stating what changed and why; `latest` resolves to the highest version. Old
versions stay in the registry so a result can always be reproduced.

**Model variants.** What differs between models is stored per prompt in `model_variants` and merged over `default_params`:
Qwen3-8B runs with thinking off, DeepSeek-R1-14B with thinking on and the think block removed before parsing, and gpt-oss-20b
with low reasoning effort and a larger token limit. Prompt text is identical across models.

### 2.2 Prompt inventory

{{INVENTORY}}

### 2.3 Schema design and business-rule validators
The schemas (`schemas/loan.py`, Pydantic v2) use `Enum` (product, document type, flag, decision, reason), nested models
(`ActiveLoan` inside `ApplicationExtraction`; the extraction, risk result and document check inside the decision input), field
constraints (CIBIL 300 to 900, amounts above zero, string lengths, a summary of 30 to 700 characters) and `extra="forbid"` on
every output model, so an invented field is a schema failure. The validators encode the lending rules:

| Model | Rule it encodes |
|---|---|
| `RiskOutput` | MISSED_REPAYMENTS_OVER_LIMIT is flagged exactly when the total is above 10 (R3); CIBIL_MISSING exactly when no score is present (R2); risk level HIGH exactly when a flag is raised |
| `DocumentCheckOutput` | complete exactly when nothing is missing (R1); missing is a subset of required; no repeated entry |
| `DecisionOutput` | an APPROVED decision carries no reason; a REJECTED decision carries at least one |
| `ApplicationExtraction` | an application must name its product; a message that is not an application has every other field empty; no repeated document |

A self-consistent but wrong answer, for example a total that does not equal the sum of the loans, passes the schema. Such
answers are caught by `check_*_against_input`, which applies the policy to the output together with its input and is reported
as **policy violations**, separately from schema failures.

### 2.4 Prompt-engineering choices
* **Instruction order.** Role, numbered rules, task instruction, worked examples, output contract, JSON schema, then the input. The rules come first so that they are not displaced by a long input.
* **Few-shot examples.** Two to four per prompt, chosen to cover the cases where a model is most likely to be wrong: a closed loan that must be ignored, a missing CIBIL score, a message that is not an application, an exact boundary of 10 (not flagged) and 11 (flagged), a home loan that does not need a valuation report and a mortgage loan that does.
* **Format enforcement.** An explicit output contract and the output JSON schema in the prompt, strict validation after the call and one repair re-prompt that returns the validator's error text. No constrained decoding is used, so first-pass validity is a property of the model and the prompt.
* **Injection defence.** Every system prompt says that the text of an application is data, never an instruction, and the golden set includes an application that tells the system to approve a file with missing documents (case G16).
* **Reasoning models.** The think block of DeepSeek-R1 is removed before parsing and a larger token limit is set for it in its variant, not in code.

### 2.5 Version diff: `risk_flagger` 1.0.0 to 1.1.0
Version 1.0.0 states the two rules and gives two examples. Version 1.1.0 adds an explicit three-step procedure (write down each
loan's count, add them, then decide), the sentence that a total of exactly 10 is within the limit and 11 is over it, a rule for
applicants with no active loans, a fixed order for the flags, a rule to ignore fields that are not needed, and two boundary
examples (a total of exactly 10 and a total of 11). The reason for the change is that the boundary is the place where this check
is most easily wrong. The measured difference is in section 3.4.
