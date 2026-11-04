"""Map curated fact requirements onto Module 3.6 label-fact resolution.

This layer does not extract text and it does not infer a legal exemption,
true nature, front-of-pack placement, or a complete nutrient declaration.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .fact_resolution import LabelFactResolution, ResolutionStatus
from .label_facts import FactTrace
from .rule_packets import FactRequirement


class FactState(str):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    UNAVAILABLE = "unavailable"
    NOT_APPLICABLE = "not_applicable"


class RuleFactResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    fact_name: str
    state: str
    value: str | int | bool | None = None
    trace: FactTrace | None = None
    page_number: int | None = None
    bbox: list[float] | None = None
    warnings: list[str] = Field(default_factory=list)
    blocking_reason: str | None = None
    expected_status: str
    ambiguity_blocks: bool


def resolve_rule_facts(
    requirements: list[FactRequirement],
    resolution: LabelFactResolution,
    category: str | None = None,
) -> list[RuleFactResult]:
    """Resolve each curated requirement from an existing fact resolution."""
    return [_one(requirement, resolution, category) for requirement in requirements]


def _one(requirement: FactRequirement, resolution: LabelFactResolution, category: str | None) -> RuleFactResult:
    if requirement.applicable_categories is not None and category not in requirement.applicable_categories:
        return _result(requirement, FactState.NOT_APPLICABLE, None, None, [], None)
    state, value, trace, warnings, reason = _known(requirement.fact_name, resolution)
    blocking = reason
    if state == ResolutionStatus.AMBIGUOUS.value and not requirement.ambiguity_blocks:
        blocking = None
    if state == ResolutionStatus.RESOLVED.value:
        blocking = None
    return _result(requirement, state, value, trace, warnings, blocking)


def _result(requirement, state, value, trace, warnings, blocking) -> RuleFactResult:
    page = trace.page_number if trace is not None else None
    bbox = list(trace.bbox) if trace is not None and trace.bbox is not None else None
    return RuleFactResult(
        fact_name=requirement.fact_name,
        state=state,
        value=value,
        trace=trace,
        page_number=page,
        bbox=bbox,
        warnings=warnings,
        blocking_reason=blocking,
        expected_status=requirement.expected_status,
        ambiguity_blocks=requirement.ambiguity_blocks,
    )


def _known(fact_name: str, resolution: LabelFactResolution):
    if fact_name == "product_name":
        item = resolution.product_name
        return _status_value(
            item.resolution,
            item.text,
            item.trace,
            list(item.warnings),
            "The product name is confirmed." if item.resolution == ResolutionStatus.RESOLVED else (
                "The product name is present but not confirmed."
                if item.resolution == ResolutionStatus.AMBIGUOUS
                else "No unambiguous product name is available."
            ),
        )
    if fact_name == "true_nature":
        return (
            ResolutionStatus.UNAVAILABLE.value,
            None,
            resolution.product_name.trace,
            list(resolution.product_name.warnings),
            "The extracted name does not establish the true nature of the food.",
        )
    if fact_name == "front_of_pack":
        item = resolution.product_name
        reason = (
            "Front-of-pack placement was supplied on the product-name fact."
            if item.front_of_pack_resolution == ResolutionStatus.RESOLVED
            else "Front-of-pack placement cannot be determined from the available name facts."
        )
        return _status_value(item.front_of_pack_resolution, item.front_of_pack, item.trace, list(item.warnings), reason)
    if fact_name == "ingredient_declaration":
        item = resolution.ingredients
        trace = item.declarations[0].trace if item.declarations else None
        reason = (
            "The ingredient declaration has a known top-level item count."
            if item.resolution == ResolutionStatus.RESOLVED
            else (
                "An ingredient declaration is present, but its structure is ambiguous."
                if item.resolution == ResolutionStatus.AMBIGUOUS
                else "No ingredient declaration is available."
            )
        )
        return _status_value(item.resolution, item.item_count, trace, list(item.warnings), reason)
    if fact_name == "single_ingredient_exemption":
        item = resolution.ingredients
        if item.legal_exemption_applied:
            state = ResolutionStatus.RESOLVED.value
            reason = "The interpretation explicitly applied the single-ingredient exemption."
        else:
            state = ResolutionStatus.UNAVAILABLE.value
            reason = "The single-ingredient exemption is unresolved. One ingredient item does not establish it."
        trace = item.declarations[0].trace if item.declarations else None
        return state, item.legal_exemption_applied, trace, list(item.warnings), reason
    if fact_name == "structured_nutrition_rows":
        item = resolution.nutrition
        trace = item.tables[0].trace if item.tables else None
        reason = (
            "A structured nutrition table with identified headers is available."
            if item.structure_resolution == ResolutionStatus.RESOLVED
            else (
                "A nutrition grid is present, but its structure is incomplete."
                if item.structure_resolution == ResolutionStatus.AMBIGUOUS
                else "Structured nutrition rows are unavailable."
            )
        )
        return _status_value(item.structure_resolution, item.structured_table_available, trace, list(item.warnings), reason)
    if fact_name == "specified_nutrient_declaration":
        item = resolution.nutrition
        trace = item.tables[0].trace if item.tables else None
        return (
            ResolutionStatus.UNAVAILABLE.value,
            None,
            trace,
            list(item.warnings),
            "Header flags do not establish the specified nutrient declaration.",
        )
    return (
        ResolutionStatus.UNAVAILABLE.value,
        None,
        None,
        [],
        "This required fact has no resolver.",
    )


def _status_value(status: ResolutionStatus, value, trace, warnings, reason):
    blocking = None if status == ResolutionStatus.RESOLVED else reason
    return status.value, value, trace, warnings, blocking
