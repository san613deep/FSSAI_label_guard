"""Fact resolution reports supported, ambiguous, and unavailable information."""

import copy

from shared.schemas import BoundingBox, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.fact_resolution import ResolutionStatus, resolve_label_facts
from modules.compliance_engine.label_facts import ProductNameFactStatus, extract_label_facts


def _element(element_id, element_type, text, panel="primary", page=None, bbox=None):
    return ExtractedLabelElement(
        element_id=element_id,
        extracted_text=text,
        element_type=element_type,
        panel_name=panel,
        source_page=page,
        bounding_box=None if bbox is None else BoundingBox(x0=bbox[0], y0=bbox[1], x1=bbox[2], y1=bbox[3]),
    )


def _label(**overrides):
    values = {
        "label_id": "LABEL-36B",
        "file_name": "sample.pdf",
        "product_name": None,
        "elements": [],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def _table(rows, column_count, header_row_count=1, **extra):
    value = {
        "column_count": column_count,
        "header_row_count": header_row_count,
        "rows": rows,
    }
    value.update(extra)
    return {"nutrition_tables": [value]}


def test_confirmed_product_name_is_resolved():
    resolved = resolve_label_facts(_label(product_name="Daily Nutrient Capsules"))
    name = resolved.product_name
    assert name.present is True
    assert name.status == ProductNameFactStatus.CONFIRMED
    assert name.resolution == ResolutionStatus.RESOLVED
    assert name.text == "Daily Nutrient Capsules"
    assert name.trace.source_type == "extracted_field"
    assert name.front_of_pack is None
    assert name.front_of_pack_resolution == ResolutionStatus.UNAVAILABLE


def test_candidate_product_name_stays_ambiguous():
    resolved = resolve_label_facts(_label(elements=[
        _element("name-1", "text", "Prime Sea Buckthorn", page=1, bbox=[10, 20, 80, 30]),
    ]))
    name = resolved.product_name
    assert name.present is True
    assert name.status == ProductNameFactStatus.CANDIDATE
    assert name.resolution == ResolutionStatus.AMBIGUOUS
    assert name.text == "Prime Sea Buckthorn"
    assert name.trace.origin == "candidate"
    assert name.front_of_pack_resolution == ResolutionStatus.UNAVAILABLE


def test_ambiguous_or_unavailable_product_name():
    ambiguous = resolve_label_facts(_label(elements=[
        _element("a", "text", "Prime Sea Buckthorn"),
        _element("b", "text", "Daily Capsules"),
    ]))
    unavailable = resolve_label_facts(_label())
    assert ambiguous.product_name.status == ProductNameFactStatus.AMBIGUOUS
    assert ambiguous.product_name.resolution == ResolutionStatus.AMBIGUOUS
    assert ambiguous.product_name.text is None
    assert ambiguous.product_name.trace is None
    assert unavailable.product_name.status == ProductNameFactStatus.UNAVAILABLE
    assert unavailable.product_name.resolution == ResolutionStatus.UNAVAILABLE
    assert unavailable.product_name.present is False


def test_location_is_resolved_only_when_present():
    located = resolve_label_facts(_label(elements=[
        _element("name-1", "text", "Prime Sea Buckthorn", page=2, bbox=[4, 5, 60, 18]),
    ]))
    unlocated = resolve_label_facts(_label(product_name="Daily Nutrient Capsules"))
    assert located.product_name.location_available is True
    assert located.product_name.location_resolution == ResolutionStatus.RESOLVED
    assert located.product_name.bbox_available is True
    assert located.product_name.bbox_resolution == ResolutionStatus.RESOLVED
    assert located.product_name.trace.page_number == 2
    assert located.product_name.trace.bbox == [4, 5, 60, 18]
    assert located.product_name.trace.panel_name == "primary"
    assert located.product_name.front_of_pack_resolution == ResolutionStatus.UNAVAILABLE
    assert unlocated.product_name.resolution == ResolutionStatus.RESOLVED
    assert unlocated.product_name.location_available is False
    assert unlocated.product_name.location_resolution == ResolutionStatus.UNAVAILABLE
    assert unlocated.product_name.bbox_available is False
    assert unlocated.product_name.bbox_resolution == ResolutionStatus.UNAVAILABLE


def test_clear_ingredient_declaration_keeps_its_item_count():
    resolved = resolve_label_facts(_label(elements=[
        _element("ing-1", "ingredients", "Sea buckthorn oil, vitamin E", page=1, bbox=[1, 2, 3, 4]),
    ]))
    ingredients = resolved.ingredients
    assert ingredients.declaration_present is True
    assert ingredients.resolution == ResolutionStatus.RESOLVED
    assert ingredients.clear is True
    assert ingredients.item_count == 2
    assert ingredients.multiple_declarations is False
    assert ingredients.legal_exemption_applied is False
    assert ingredients.declarations[0].trace.page_number == 1
    assert ingredients.declarations[0].trace.bbox == [1, 2, 3, 4]


def test_ambiguous_ingredient_declaration_is_not_counted():
    resolved = resolve_label_facts(_label(elements=[
        _element("ing-1", "ingredients", "honey and lemon"),
    ]))
    ingredients = resolved.ingredients
    assert ingredients.declaration_present is True
    assert ingredients.resolution == ResolutionStatus.AMBIGUOUS
    assert ingredients.clear is False
    assert ingredients.item_count is None
    assert ingredients.legal_exemption_applied is False


def test_missing_ingredient_declaration_is_unavailable():
    resolved = resolve_label_facts(_label())
    ingredients = resolved.ingredients
    assert ingredients.declaration_present is False
    assert ingredients.resolution == ResolutionStatus.UNAVAILABLE
    assert ingredients.item_count is None
    assert ingredients.declaration_count == 0
    assert ingredients.multiple_declarations is False
    assert ingredients.legal_exemption_applied is False


def test_structured_table_resolves_per_100_g():
    resolved = resolve_label_facts(_label(), _table(
        [["Nutrient", "Per 100 g"], ["Energy", "20 kcal"]],
        column_count=2,
        page_number=2,
        bbox=[1, 2, 30, 40],
        status="ok",
    ))
    nutrition = resolved.nutrition
    assert nutrition.structured_table_available is True
    assert nutrition.structure_resolution == ResolutionStatus.RESOLVED
    assert nutrition.incomplete is False
    assert nutrition.per_100_g.present is True
    assert nutrition.per_100_g.resolution == ResolutionStatus.RESOLVED
    assert nutrition.per_100_g.headers == ["Per 100 g"]
    assert nutrition.tables[0].trace.page_number == 2
    assert nutrition.tables[0].trace.bbox == [1.0, 2.0, 30.0, 40.0]


def test_structured_table_resolves_per_serving():
    resolved = resolve_label_facts(_label(), _table(
        [["Nutrient", "Per serve"], ["Energy", "2 kcal"]],
        column_count=2,
    ))
    serving = resolved.nutrition.serving_basis
    assert serving.present is True
    assert serving.resolution == ResolutionStatus.RESOLVED
    assert serving.headers == ["Per serve"]
    assert resolved.nutrition.per_100_g.present is False
    assert resolved.nutrition.per_100_g.resolution == ResolutionStatus.RESOLVED


def test_rda_header_is_resolved_from_the_structured_table():
    resolved = resolve_label_facts(_label(), _table(
        [["Nutrients", "Per Serving", "*% RDA Per Serving"], ["Energy", "2.00 kcal", "0.10%"]],
        column_count=3,
    ))
    rda = resolved.nutrition.rda
    assert rda.present is True
    assert rda.resolution == ResolutionStatus.RESOLVED
    assert rda.headers == ["*% RDA Per Serving"]
    assert resolved.nutrition.serving_basis.present is True
    assert "sufficiency" in " ".join(resolved.nutrition.warnings)


def test_flattened_or_missing_nutrition_is_unavailable():
    flattened = resolve_label_facts(_label(elements=[
        _element("nut-1", "nutrition_table", "Energy | 20 kcal | 10 kcal"),
    ]))
    missing = resolve_label_facts(_label())
    for resolved in (flattened, missing):
        assert resolved.nutrition.structured_table_available is False
        assert resolved.nutrition.structure_resolution == ResolutionStatus.UNAVAILABLE
        assert resolved.nutrition.incomplete is False
        assert resolved.nutrition.tables == []
        assert resolved.nutrition.per_100_g.present is None
        assert resolved.nutrition.per_100_g.resolution == ResolutionStatus.UNAVAILABLE
        assert resolved.nutrition.serving_basis.resolution == ResolutionStatus.UNAVAILABLE
        assert resolved.nutrition.rda.resolution == ResolutionStatus.UNAVAILABLE
    assert flattened.nutrition.flattened_element_count == 1
    assert missing.nutrition.flattened_element_count == 0


def test_resolution_does_not_mutate_inputs_or_facts():
    extraction = _table([["Nutrient", "Per 100 g"], ["Energy", "20 kcal"]], column_count=2)
    label = _label(
        product_name="Daily Nutrient Capsules",
        elements=[_element("ing-1", "ingredients", "Sea buckthorn oil")],
    )
    before_label = label.model_dump()
    before_extraction = copy.deepcopy(extraction)
    before_facts = extract_label_facts(label, extraction).model_dump()
    first = resolve_label_facts(label, extraction)
    second = resolve_label_facts(label, extraction)
    assert label.model_dump() == before_label
    assert extraction == before_extraction
    assert extract_label_facts(label, extraction).model_dump() == before_facts
    assert first.model_dump() == second.model_dump()
    assert "violation_findings" not in first.model_dump()
