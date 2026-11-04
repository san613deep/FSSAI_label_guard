"""Run Module 3.8 and then apply reviewer-decision gates.

The Module 3.8 assessment is preserved. This layer does not create a
ComplianceFinding, including when a synthetic decision reaches finding permission.
"""

from __future__ import annotations

from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

from shared.schemas import ComplianceFinding, ExtractedLabel

from .assessment import ComplianceAssessment, run_compliance_assessment
from .decision_index import load_decisions, load_index, superseded_ids
from .evidence import load_registry
from .legal_decisions import ReviewerDecision, load_decision, non_enforceable_reasons, store_layout
from .verification_gates import GateResult, evaluate_gates


class VerifiedAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    module3: ComplianceAssessment
    decisions: list[ReviewerDecision | None] = Field(default_factory=list)
    gate_results: list[GateResult] = Field(default_factory=list)
    violation_findings: list[ComplianceFinding] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


def run_verified_assessment(
    label: ExtractedLabel,
    extraction_data: dict | None = None,
    product_category: str | None = None,
    registry_path: Path | None = None,
    curated_legal_path: Path | None = None,
) -> VerifiedAssessment:
    """Assess a label without changing the Module 3.8 result or the evidence registry."""
    if not isinstance(label, ExtractedLabel):
        raise TypeError("run_verified_assessment expects an ExtractedLabel")
    module3 = run_compliance_assessment(
        label,
        extraction_data,
        product_category,
        registry_path,
    )
    layout = store_layout(curated_legal_path)
    index = load_index(layout.root)
    replaced = superseded_ids(load_decisions(layout.root))
    blocked = set(non_enforceable_reasons(layout.root))
    registry, _load_error = load_registry(registry_path)
    selected = []
    gate_results = []
    limitations = []
    for entry in index.entries:
        path = layout.decisions / f"{entry.decision_id}.json"
        loaded = load_decision(path) if path.is_file() else None
        is_current = loaded is not None and loaded.decision_id not in replaced
        selected.append(loaded if is_current else None)
        present = _registry_record_present(registry, entry.registry_id)
        if present is False:
            limitations.append(
                f"Registry record {entry.registry_id} was not found and was not marked verified."
            )
        gate_results.append(evaluate_gates(
            loaded,
            current_decision_id=loaded.decision_id if is_current else None,
            superseded=loaded is not None and loaded.decision_id in replaced,
            non_enforceable_ids=blocked,
        ))
    return VerifiedAssessment(
        module3=module3,
        decisions=selected,
        gate_results=gate_results,
        violation_findings=[],
        limitations=limitations,
    )


def _registry_record_present(registry, registry_id: str) -> bool | None:
    if registry is None:
        return None
    return registry.get(registry_id) is not None
