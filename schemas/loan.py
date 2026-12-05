"""Pydantic v2 input and output models for the four prompts of the loan application check.

Business rules encoded as validators (policy owner's rules R1 to R3, see data/policy.yaml):
  - RiskOutput: MISSED_REPAYMENTS_OVER_LIMIT is flagged exactly when the total is above 10 (R3);
    CIBIL_MISSING exactly when no score is present (R2); the risk level is HIGH exactly when a flag is raised.
  - DocumentCheckOutput: complete is true exactly when nothing is missing (R1).
  - DecisionOutput: APPROVED cannot carry a reason, REJECTED must carry at least one.
Functions `check_*_against_input` apply the rules to an output together with its input, so a self-consistent but wrong
answer (for example a wrong total) is still caught.
"""
from __future__ import annotations

from enum import Enum
from typing import Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

import policy


class Product(str, Enum):
    HOME_LOAN = "home_loan"
    MORTGAGE_LOAN = "mortgage_loan"


class DocumentType(str, Enum):
    APPLICATION_FORM = "application_form"
    PHOTO_ID = "photo_id"
    PAN_CARD = "pan_card"
    ADDRESS_PROOF = "address_proof"
    INCOME_PROOF = "income_proof"
    BANK_STATEMENTS = "bank_statements"
    PROPERTY_DOCUMENTS = "property_documents"
    PROPERTY_VALUATION_REPORT = "property_valuation_report"


class RiskFlag(str, Enum):
    CIBIL_MISSING = "CIBIL_MISSING"
    MISSED_REPAYMENTS_OVER_LIMIT = "MISSED_REPAYMENTS_OVER_LIMIT"


class RiskLevel(str, Enum):
    LOW = "LOW"
    HIGH = "HIGH"


class Decision(str, Enum):
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"


class Reason(str, Enum):
    MISSING_DOCUMENTS = "MISSING_DOCUMENTS"
    CIBIL_MISSING = "CIBIL_MISSING"
    MISSED_REPAYMENTS_OVER_LIMIT = "MISSED_REPAYMENTS_OVER_LIMIT"


class Strict(BaseModel):
    """Output models forbid extra fields: an invented field is a schema failure, not something to ignore."""
    model_config = ConfigDict(extra="forbid")


# ------------------------------------------------------------------ shared building blocks
class ActiveLoan(Strict):
    lender: str = Field(min_length=1, max_length=80, description="Name of the lender of this ACTIVE loan.")
    missed_repayments: int = Field(ge=0, le=200, description="Times the applicant failed to repay on time on this loan.")


class ApplicationExtraction(Strict):
    is_loan_application: bool = Field(description="False when the text is not a home loan or mortgage loan application.")
    applicant_name: Optional[str] = Field(default=None, min_length=2, max_length=80)
    product: Optional[Product] = Field(default=None)
    loan_amount_inr: Optional[int] = Field(default=None, gt=0, le=10_000_000_000, description="Requested amount in rupees.")
    cibil_score: Optional[int] = Field(default=None, ge=300, le=900)
    active_loans: List[ActiveLoan] = Field(default_factory=list, description="Only loans that are still active.")
    documents_submitted: List[DocumentType] = Field(default_factory=list)

    @field_validator("documents_submitted")
    @classmethod
    def _unique_documents(cls, v):
        if len(set(v)) != len(v):
            raise ValueError("documents_submitted must not repeat a document type")
        return v

    @model_validator(mode="after")
    def _application_rules(self):
        if self.is_loan_application and self.product is None:
            raise ValueError("a loan application must name its product (home_loan or mortgage_loan)")
        if not self.is_loan_application and (self.product or self.cibil_score is not None or self.active_loans
                                             or self.documents_submitted or self.loan_amount_inr is not None):
            raise ValueError("when is_loan_application is false every other field must be empty")
        return self


# ------------------------------------------------------------------ prompt 1: application_extractor
class ExtractorInput(BaseModel):
    application_text: str = Field(min_length=10, max_length=20000)


class ExtractorOutput(ApplicationExtraction):
    pass


# ------------------------------------------------------------------ prompt 2: risk_flagger
class RiskInput(BaseModel):
    extraction: ApplicationExtraction


class RiskOutput(Strict):
    total_missed_repayments: int = Field(ge=0, description="Sum of missed_repayments over all active loans.")
    cibil_present: bool
    flags: List[RiskFlag] = Field(default_factory=list)
    risk_level: RiskLevel

    @model_validator(mode="after")
    def _risk_rules(self):
        flags = set(self.flags)
        if len(flags) != len(self.flags):
            raise ValueError("flags must not repeat")
        over = self.total_missed_repayments > policy.max_missed()
        if over != (RiskFlag.MISSED_REPAYMENTS_OVER_LIMIT in flags):
            raise ValueError("R3: MISSED_REPAYMENTS_OVER_LIMIT must be flagged exactly when the total is above %d" % policy.max_missed())
        if (not self.cibil_present) != (RiskFlag.CIBIL_MISSING in flags):
            raise ValueError("R2: CIBIL_MISSING must be flagged exactly when cibil_present is false")
        if (self.risk_level == RiskLevel.HIGH) != bool(flags):
            raise ValueError("risk_level must be HIGH exactly when at least one flag is raised")
        return self


# ------------------------------------------------------------------ prompt 3: document_validator
class DocumentCheckInput(BaseModel):
    extraction: ApplicationExtraction


class DocumentCheckOutput(Strict):
    required: List[DocumentType] = Field(min_length=1)
    missing: List[DocumentType] = Field(default_factory=list)
    complete: bool

    @model_validator(mode="after")
    def _document_rules(self):
        if not set(self.missing) <= set(self.required):
            raise ValueError("missing documents must be a subset of the required documents")
        if len(set(self.missing)) != len(self.missing) or len(set(self.required)) != len(self.required):
            raise ValueError("document lists must not repeat an entry")
        if self.complete != (not self.missing):
            raise ValueError("R1: complete must be true exactly when no document is missing")
        return self


# ------------------------------------------------------------------ prompt 4: decision_summariser
class DecisionInput(BaseModel):
    extraction: ApplicationExtraction
    risk: RiskOutput
    document_check: DocumentCheckOutput


class DecisionOutput(Strict):
    decision: Decision
    reasons: List[Reason] = Field(default_factory=list)
    summary: str = Field(min_length=30, max_length=700, description="Plain-language summary for the credit file.")

    @model_validator(mode="after")
    def _decision_rules(self):
        if len(set(self.reasons)) != len(self.reasons):
            raise ValueError("reasons must not repeat")
        if self.decision == Decision.APPROVED and self.reasons:
            raise ValueError("an APPROVED decision cannot list rejection reasons")
        if self.decision == Decision.REJECTED and not self.reasons:
            raise ValueError("a REJECTED decision must list at least one reason")
        return self


# ------------------------------------------------------------------ rule checks that need the input as well
def check_risk_against_input(inp: Dict, out: Dict) -> List[str]:
    ref = policy.risk(inp["extraction"])
    errs = []
    if out["total_missed_repayments"] != ref["total_missed_repayments"]:
        errs.append("total_missed_repayments is %s but the active loans add up to %s" % (out["total_missed_repayments"], ref["total_missed_repayments"]))
    if out["cibil_present"] != ref["cibil_present"]:
        errs.append("cibil_present does not match the extraction")
    return errs


def check_documents_against_input(inp: Dict, out: Dict) -> List[str]:
    ref = policy.doc_check(inp["extraction"])
    errs = []
    if set(out["required"]) != set(ref["required"]):
        errs.append("required documents are not the policy list for %s" % inp["extraction"]["product"])
    if set(out["missing"]) != set(ref["missing"]):
        errs.append("missing documents are wrong")
    return errs


def check_decision_against_input(inp: Dict, out: Dict) -> List[str]:
    ref = policy.decide(inp["extraction"])
    errs = []
    if out["decision"] != ref["decision"]:
        errs.append("decision %s breaks the policy, which gives %s" % (out["decision"], ref["decision"]))
    if set(out["reasons"]) != set(ref["reasons"]):
        errs.append("reasons are not the policy reasons %s" % ref["reasons"])
    return errs


INPUT_MODELS = {"application_extractor": ExtractorInput, "risk_flagger": RiskInput, "document_validator": DocumentCheckInput,
                "decision_summariser": DecisionInput}
OUTPUT_MODELS = {"application_extractor": ExtractorOutput, "risk_flagger": RiskOutput, "document_validator": DocumentCheckOutput,
                 "decision_summariser": DecisionOutput}
CROSS_CHECKS = {"application_extractor": None, "risk_flagger": check_risk_against_input,
                "document_validator": check_documents_against_input, "decision_summariser": check_decision_against_input}
