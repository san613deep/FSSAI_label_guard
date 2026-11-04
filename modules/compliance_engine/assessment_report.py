"""Build the report-ready review from a curated rule assessment.

The report is the source of truth for the workbook. Observation status stays
on each row so a Deficiency Review line is not treated as a confirmed finding
unless the evaluation created one.
"""

from __future__ import annotations

import json

from pydantic import BaseModel, ConfigDict, Field

from .rule_candidates import default_curated_rule_packet_path
from .rule_fact_requirements import RuleFactResult
from .rule_packet_evaluator import CuratedFinding, CuratedRuleAssessment, GateStep, PacketEvaluation


STATUS_LABELS = {
    "confirmed_finding": "Confirmed finding:",
    "review_observation": "Review observation:",
    "missing_evidence": "Missing evidence:",
    "unresolved_fact_or_exemption": "Unresolved:",
    "human_review_required": "Human review:",
}

_NO_ROW = {"out_of_scope", "condition_not_met"}
_MISSING = {"missing_link", "missing_decision", "rejected_decision"}
_UNRESOLVED = {"unresolved_fact", "unresolved_exemption"}


class RiskGuideRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: str
    definition: str
    action: str


class SummaryRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item: str
    details: str


class ReviewObservation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    observation_status: str
    rule_id: str | None = None
    version: str | None = None
    finding_id: str | None = None
    source_url: str | None = None
    priority_text: str | None = None
    fact_results: list[RuleFactResult] = Field(default_factory=list)
    gates: list[GateStep] = Field(default_factory=list)
    label_element: str
    applicable_provision: str
    existing_declaration: str
    deficiency_observed: str
    suggested_wording: str
    corrective_action: str
    risk_category: str
    risk_rationale: str
    supporting_reference: str


class AssessmentReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label_id: str
    file_name: str
    product_name: str
    product_category: str | None = None
    extraction_timestamp: str
    observations: list[ReviewObservation] = Field(default_factory=list)
    findings: list[CuratedFinding] = Field(default_factory=list)
    high_count: int
    moderate_count: int
    low_count: int
    summary_rows: list[SummaryRow] = Field(default_factory=list)
    risk_guide: list[RiskGuideRow] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


def load_risk_guide() -> list[RiskGuideRow]:
    path = default_curated_rule_packet_path() / "risk_guide.json"
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [RiskGuideRow.model_validate(item) for item in payload.get("rows") or []]


def build_assessment_report(assessment: CuratedRuleAssessment) -> AssessmentReport:
    """Map packet evaluations to review observations and summary counts."""
    observations = [item for item in (_observation(evaluation) for evaluation in assessment.evaluations) if item is not None]
    high = sum(1 for item in observations if item.risk_category == "High")
    moderate = sum(1 for item in observations if item.risk_category == "Moderate")
    low = sum(1 for item in observations if item.risk_category == "Low")
    product = assessment.product_name or "Not available"
    scope = _scope(observations)
    basis = _basis(assessment.file_name, assessment.limitations)
    priorities = _priorities(observations)
    references = _references(observations)
    summary = [
        SummaryRow(item="Product", details=product),
        SummaryRow(item="Review scope", details=scope),
        SummaryRow(item="Review basis", details=basis),
        SummaryRow(item="High risk observations", details=str(high)),
        SummaryRow(item="Moderate risk observations", details=str(moderate)),
        SummaryRow(item="Low risk observations", details=str(low)),
        SummaryRow(item="Immediate priorities", details=priorities),
        *references,
    ]
    return AssessmentReport(
        label_id=assessment.label_id,
        file_name=assessment.file_name,
        product_name=product,
        product_category=assessment.product_category,
        extraction_timestamp=assessment.extraction_timestamp.isoformat(),
        observations=observations,
        findings=list(assessment.findings),
        high_count=high,
        moderate_count=moderate,
        low_count=low,
        summary_rows=summary,
        risk_guide=load_risk_guide(),
        limitations=list(assessment.limitations),
    )


def _observation(evaluation: PacketEvaluation) -> ReviewObservation | None:
    status = _status(evaluation)
    if status is None:
        return None
    body = evaluation.observation_text or _reason(evaluation)
    risk = evaluation.risk_category or "Not assigned"
    rationale = evaluation.risk_rationale or _reason(evaluation)
    return ReviewObservation(
        observation_status=status,
        rule_id=evaluation.rule_id,
        version=evaluation.version,
        finding_id=None if evaluation.finding is None else evaluation.finding.finding_id,
        source_url=evaluation.source_url,
        priority_text=evaluation.priority_text,
        fact_results=list(evaluation.fact_results),
        gates=list(evaluation.gates),
        label_element=evaluation.title or "Untitled rule",
        applicable_provision=_provision(evaluation),
        existing_declaration=evaluation.existing_declaration or "Not available on the extracted label",
        deficiency_observed=f"{STATUS_LABELS[status]} {body}",
        suggested_wording=evaluation.suggested_wording or "No curated wording is available.",
        corrective_action=evaluation.evidence_required or _reason(evaluation),
        risk_category=risk,
        risk_rationale=rationale,
        supporting_reference=_support(evaluation),
    )


def _status(evaluation: PacketEvaluation) -> str | None:
    if evaluation.block_kind in _NO_ROW:
        return None
    if evaluation.block_kind == "finding_created" or evaluation.finding is not None:
        return "confirmed_finding"
    if evaluation.block_kind in _MISSING:
        return "missing_evidence"
    if evaluation.block_kind in _UNRESOLVED:
        return "unresolved_fact_or_exemption"
    if evaluation.block_kind == "human_review" or evaluation.human_review_required:
        return "human_review_required"
    return "review_observation"


def _provision(evaluation: PacketEvaluation) -> str:
    if evaluation.block_kind == "missing_link" or not evaluation.source_document_id:
        return "No provision was linked. Stored legal verification was not upgraded."
    name = evaluation.source_document_name or evaluation.source_document_id
    number = evaluation.provision_number or "unnumbered"
    verification = evaluation.legal_verification or "not_verified"
    return f"{name}, provision {number} (indicative). Stored legal verification: {verification}."


def _support(evaluation: PacketEvaluation) -> str:
    parts = [
        evaluation.registry_id,
        evaluation.original_provision_id,
        evaluation.source_document_name or evaluation.source_document_id,
    ]
    if evaluation.pdf_page_start is not None:
        parts.append(f"pages {evaluation.pdf_page_start}-{evaluation.pdf_page_end}")
    if evaluation.source_url:
        parts.append(evaluation.source_url)
    parts.append(f"legal verification {evaluation.legal_verification or 'not_verified'}")
    return "; ".join(part for part in parts if part)


def _reason(evaluation: PacketEvaluation) -> str:
    failed = [step.reason for step in evaluation.gates if not step.passed and step.reason != "An earlier gate did not pass."]
    if failed:
        return failed[0]
    if evaluation.reasons:
        return evaluation.reasons[0]
    return "The assessment did not produce a curated observation reason."


def _scope(observations: list[ReviewObservation]) -> str:
    names = []
    for item in observations:
        if item.applicable_provision.startswith("No provision was linked"):
            continue
        document = item.applicable_provision.split(", provision ", 1)[0]
        if document not in names:
            names.append(document)
    if not names:
        return "No source document was linked."
    return "; ".join(names)


def _basis(file_name: str, limitations: list[str]) -> str:
    if limitations:
        return f"Extracted label {file_name}. " + " ".join(limitations)
    return f"Extracted label {file_name}."


def _priorities(observations: list[ReviewObservation]) -> str:
    highs = [item for item in observations if item.risk_category == "High"]
    if not highs:
        return "No high-risk observation was produced."
    lines = []
    for index, item in enumerate(highs, start=1):
        body = item.priority_text or f"{item.label_element}. {STATUS_LABELS[item.observation_status]}"
        lines.append(f"{index}. {body}")
    return " ".join(lines)


def _references(observations: list[ReviewObservation]) -> list[SummaryRow]:
    urls = []
    for item in observations:
        if item.source_url and item.source_url not in urls:
            urls.append(item.source_url)
    if not urls:
        return [SummaryRow(item="Official reference", details="No source URL is stored on the linked evidence.")]
    return [SummaryRow(item="Official reference", details=url) for url in urls]
