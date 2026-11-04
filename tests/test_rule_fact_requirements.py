"""Curated fact requirements reuse Module 3.6 and do not infer exemptions."""

from modules.compliance_engine.fact_resolution import (
    BasisResolution,
    IngredientDeclarationResolution,
    IngredientResolution,
    LabelFactResolution,
    NutritionResolution,
    NutritionTableResolution,
    ProductNameResolution,
    ResolutionStatus,
)
from modules.compliance_engine.label_facts import FactTrace, ProductNameFactStatus
from modules.compliance_engine.rule_fact_requirements import resolve_rule_facts
from modules.compliance_engine.rule_packets import FactRequirement
from shared.schemas import ExtractedLabel
from modules.compliance_engine.fact_resolution import resolve_label_facts


def _trace(page=2):
    return FactTrace(
        source_type="extracted_field",
        source_identifier="product_name",
        source_text="Daily Nutrient Capsules",
        page_number=page,
        bbox=[1.0, 2.0, 3.0, 4.0],
        origin="extracted",
    )


def _basis(status=ResolutionStatus.UNAVAILABLE):
    return BasisResolution(resolution=status)


def _resolution(name_status=ProductNameFactStatus.CONFIRMED, name_resolution=ResolutionStatus.RESOLVED, **name):
    values = {
        "present": name_resolution != ResolutionStatus.UNAVAILABLE,
        "status": name_status,
        "resolution": name_resolution,
        "text": None if name_resolution == ResolutionStatus.UNAVAILABLE else "Daily Nutrient Capsules",
        "location_available": True,
        "location_resolution": ResolutionStatus.RESOLVED,
        "bbox_available": True,
        "bbox_resolution": ResolutionStatus.RESOLVED,
        "front_of_pack": None,
        "front_of_pack_resolution": ResolutionStatus.UNAVAILABLE,
        "trace": _trace(),
    }
    values.update(name)
    ingredient_trace = FactTrace(source_type="element", page_number=1, bbox=[1, 1, 2, 2])
    return LabelFactResolution(
        label_id="LABEL-FACTS",
        product_name=ProductNameResolution(**values),
        ingredients=IngredientResolution(
            declaration_present=True,
            resolution=ResolutionStatus.RESOLVED,
            item_count=1,
            clear=True,
            multiple_declarations=False,
            declaration_count=1,
            legal_exemption_applied=False,
            declarations=[IngredientDeclarationResolution(
                original_text="Vitamin C",
                item_count=1,
                resolution=ResolutionStatus.RESOLVED,
                trace=ingredient_trace,
            )],
        ),
        nutrition=NutritionResolution(
            structured_table_available=True,
            structure_resolution=ResolutionStatus.RESOLVED,
            incomplete=False,
            per_100_g=_basis(ResolutionStatus.RESOLVED),
            per_100_ml=_basis(),
            serving_basis=_basis(),
            rda=_basis(),
            table_count=1,
            flattened_element_count=0,
            tables=[NutritionTableResolution(
                structure_resolution=ResolutionStatus.RESOLVED,
                incomplete=False,
                per_100_g=_basis(ResolutionStatus.RESOLVED),
                per_100_ml=_basis(),
                serving_basis=_basis(),
                rda=_basis(),
                trace=FactTrace(source_type="table", page_number=3, bbox=[4, 5, 6, 7]),
            )],
        ),
    )


def _need(name, **overrides):
    values = {"fact_name": name}
    values.update(overrides)
    return FactRequirement(**values)


def test_confirmed_name_keeps_its_trace():
    result = resolve_rule_facts([_need("product_name")], _resolution())[0]
    assert result.state == "resolved"
    assert result.value == "Daily Nutrient Capsules"
    assert result.page_number == 2
    assert result.bbox == [1.0, 2.0, 3.0, 4.0]
    assert result.trace.source_identifier == "product_name"
    assert result.blocking_reason is None


def test_ambiguous_name_blocks_and_a_missing_name_is_unavailable():
    ambiguous = resolve_rule_facts(
        [_need("product_name")],
        _resolution(ProductNameFactStatus.CANDIDATE, ResolutionStatus.AMBIGUOUS),
    )[0]
    assert ambiguous.state == "ambiguous"
    assert ambiguous.blocking_reason
    missing = resolve_rule_facts(
        [_need("product_name")],
        _resolution(ProductNameFactStatus.UNAVAILABLE, ResolutionStatus.UNAVAILABLE, text=None, present=False),
    )[0]
    assert missing.state == "unavailable"
    assert missing.blocking_reason


def test_legal_conclusions_are_not_inferred_from_structural_facts():
    resolution = _resolution()
    found = {
        item.fact_name: item
        for item in resolve_rule_facts([
            _need("true_nature"),
            _need("front_of_pack"),
            _need("single_ingredient_exemption"),
            _need("specified_nutrient_declaration"),
            _need("unknown_fact"),
        ], resolution)
    }
    assert found["true_nature"].state == "unavailable"
    assert found["front_of_pack"].state == "unavailable"
    assert found["single_ingredient_exemption"].state == "unavailable"
    assert found["single_ingredient_exemption"].value is False
    assert found["specified_nutrient_declaration"].state == "unavailable"
    assert "no resolver" in found["unknown_fact"].blocking_reason


def test_one_ingredient_on_a_label_does_not_apply_the_exemption():
    from shared.schemas import ExtractedLabelElement
    label = ExtractedLabel(
        label_id="LABEL-ONE",
        file_name="sample.pdf",
        elements=[ExtractedLabelElement(
            element_id="ing-1",
            extracted_text="Vitamin C",
            element_type="ingredients",
        )],
    )
    resolution = resolve_label_facts(label)
    result = resolve_rule_facts([_need("single_ingredient_exemption")], resolution)[0]
    assert resolution.ingredients.legal_exemption_applied is False
    assert result.state == "unavailable"


def test_a_fact_can_be_explicitly_not_applicable():
    result = resolve_rule_facts(
        [_need("product_name", applicable_categories=["nutraceutical"])],
        _resolution(),
        category="health_supplement",
    )[0]
    assert result.state == "not_applicable"
    assert result.blocking_reason is None
