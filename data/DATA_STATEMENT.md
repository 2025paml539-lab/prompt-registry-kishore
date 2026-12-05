# Data handling statement

**All data in this repository is synthetic.** The 20 application texts in `data/golden_set.jsonl` were written for this
exercise to look like short home loan and mortgage loan applications. Every applicant name is invented, every lender is a
well-known public bank or finance company named only as the holder of an invented loan, and every figure (loan amount,
CIBIL score, number of late payments) is invented. No real customer, application, credit report, identity document,
account number, PAN, Aadhaar number, address or telephone number was used, and none appears in any file. No data of my
employer left the organisation.

**What is real and what is simulated.** The process is real: a loan products manager decides whether home loan and mortgage
loan applications meet the policy. The lending policy in `data/policy.yaml` is a simplified model of that decision, with three
conditions (R1 all mandatory documents present, R2 a CIBIL score present, R3 not more than 10 missed repayments in total over
the active loans). The document lists per product and the way the 10 is counted are choices made for this exercise, and are
listed at the bottom of `data/policy.yaml`. The policy is not the approved credit policy of any lender.

**Where the ground truth comes from.** (1) For each case the extraction truth (what the text states) was written by hand in
`data/cases.py`. (2) The risk result, the document check and the decision are not typed: `data/build_golden.py` derives them
from the extraction with `policy.py`, the reference implementation of the three rules. (3) `python evaluate.py --check-golden`
validates every gold record against the Pydantic schemas and against the policy, and the offline test suite checks that a
model that returns the gold outputs scores 1.0 on every prompt.

**Composition.** 20 cases: easy 4, medium 8, hard 6, adversarial 2; 9 APPROVED, 10 REJECTED, 1 not an application. 8 cases are edge or
adversarial: an exact boundary (10 missed repayments, and 11), a closed loan that must be ignored, an ambiguous product, a
prompt-injection sentence inside an application, an out-of-scope message, a 424-word application with the facts buried in it,
and an application with missing fields.

**Secrets.** No API key is stored in the repository. The hosted model (gpt-oss-20b on Groq) is called with a key read from the
environment variable `GROQ_API_KEY`.
