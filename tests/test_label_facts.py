"""Label facts stay read-only and do not decide compliance."""

import copy

from shared.schemas import BoundingBox, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.label_facts import ProductNameFactStatus, extract_label_facts
from modules.compliance_engine.label_interpretation import interpret_label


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
        "label_id": "LABEL-36A",
        "file_name": "sample.pdf",
        "product_name": None,
        "elements": [],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def test_confirmed_product_name_is_present_and_keeps_its_source():
    facts = extract_label_facts(_label(product_name="Daily Nutrient Capsules"))
    name = facts.product_name
    assert name.present is True
    assert name.status == ProductNameFactStatus.CONFIRMED
    assert name.text == "Daily Nutrient Capsules"
    assert name.trace.source_type == "extracted_field"
    assert name.trace.source_identifier == "product_name"
    assert name.trace.source_text == "Daily Nutrient Capsules"
    assert name.trace.origin == "extracted"
    assert name.front_of_pack is None


def test_candidate_product_name_is_not_confirmed():
    facts = extract_label_facts(_label(elements=[
        _element("name-1", "text", "Prime Sea Buckthorn", page=1, bbox=[10, 20, 80, 30]),
    ]))
    name = facts.product_name
    assert name.present is True
    assert name.status == ProductNameFactStatus.CANDIDATE
    assert name.status != ProductNameFactStatus.CONFIRMED
    assert name.text == "Prime Sea Buckthorn"
    assert name.trace.origin == "candidate"
    assert name.trace.source_identifier == "name-1"


def test_ambiguous_or_unavailable_name_does_not_invent_text_or_coordinates():
    ambiguous = extract_label_facts(_label(elements=[
        _element("a", "text", "Prime Sea Buckthorn"),
        _element("b", "text", "Daily Capsules"),
    ]))
    unavailable = extract_label_facts(_label())
    for facts in (ambiguous, unavailable):
        assert facts.product_name.present is False
        assert facts.product_name.text is None
        assert facts.product_name.trace is None
        assert facts.product_name.front_of_pack is None
    assert ambiguous.product_name.status == ProductNameFactStatus.AMBIGUOUS
    assert unavailable.product_name.status == ProductNameFactStatus.UNAVAILABLE


def test_ingredient_declaration_preserves_top_level_parts():
    facts = extract_label_facts(_label(elements=[
        _element("ing-1", "ingredients", "Ingredients: Sea buckthorn oil, vitamin E"),
    ]))
    declaration = facts.ingredients.declarations[0]
    assert declaration.original_text == "Ingredients: Sea buckthorn oil, vitamin E"
    assert declaration.parts == ["Sea buckthorn oil", "vitamin E"]
    assert declaration.top_level_item_count == 2
    assert facts.ingredients.declaration_present is True
    assert facts.ingredients.declaration_count == 1


def test_commas_inside_parentheses_do_not_increase_the_item_count():
    text = "Blend (tocopherol, ascorbyl palmitate)"
    facts = extract_label_facts(_label(elements=[_element("ing-1", "ingredients", text)]))
    declaration = facts.ingredients.declarations[0]
    assert declaration.parts == [text]
    assert declaration.top_level_item_count == 1
    assert facts.ingredients.item_count == 1


def test_single_ingredient_item_does_not_create_a_legal_exemption():
    facts = extract_label_facts(_label(elements=[
        _element("ing-1", "ingredients", "Sea buckthorn oil"),
    ]))
    assert facts.ingredients.item_count == 1
    assert facts.ingredients.legal_exemption_applied is False
    assert "exemption" in " ".join(facts.ingredients.limitations)
    assert "violation_findings" not in facts.model_dump()


def test_multiple_ingredient_items_are_counted():
    facts = extract_label_facts(_label(elements=[
        _element("ing-1", "ingredients", "Sea buckthorn oil, vitamin E, zinc"),
    ]))
    assert facts.ingredients.declarations[0].parts == ["Sea buckthorn oil", "vitamin E", "zinc"]
    assert facts.ingredients.item_count == 3
    assert facts.ingredients.structure_status == "multiple_ingredients_candidate"


def test_ambiguous_ingredient_parsing_is_unknown():
    facts = extract_label_facts(_label(elements=[
        _element("ing-1", "ingredients", "honey and lemon"),
    ]))
    declaration = facts.ingredients.declarations[0]
    assert declaration.ambiguous is True
    assert declaration.parsing_status == "unknown"
    assert declaration.parts == []
    assert declaration.top_level_item_count is None
    assert facts.ingredients.item_count is None
    assert facts.ingredients.structure_status == "unknown"
    assert facts.ingredients.legal_exemption_applied is False


def test_structured_nutrition_preserves_rows_and_column_count():
    extraction = {"nutrition_tables": [{
        "title": "Nutrition Information",
        "column_count": 4,
        "header_row_count": 1,
        "status": "ok",
        "rows": [
            ["Nutrients", "Per 100 g", "Per Serving", "*% RDA Per Serving"],
            ["Energy", "363.63 kcal", "2.00 kcal", "0.10%"],
        ],
    }]}
    facts = extract_label_facts(_label(), extraction)
    table = facts.nutrition.tables[0]
    assert facts.nutrition.structured_table_available is True
    assert table.rows == extraction["nutrition_tables"][0]["rows"]
    assert table.column_count == 4
    assert table.status == "ok"
    assert table.row_labels == ["Energy"]


def test_flattened_nutrition_text_does_not_become_a_structured_table():
    facts = extract_label_facts(_label(elements=[
        _element("nut-1", "nutrition_table", "Energy | 20 kcal | 10 kcal"),
    ]))
    assert facts.nutrition.structured_table_available is False
    assert facts.nutrition.tables == []
    assert facts.nutrition.flattened_element_count == 1


def test_per_100_basis_detection_is_conservative():
    extraction = {"nutrition_tables": [{
        "column_count": 3,
        "header_row_count": 1,
        "rows": [
            ["Nutrient", "Per   100   g", "PER 100 ML"],
            ["Energy", "Per 100 g", "20 kcal"],
        ],
    }]}
    table = extract_label_facts(_label(), extraction).nutrition.tables[0]
    assert table.per_100_g_present is True
    assert table.per_100_g_headers == ["Per   100   g"]
    assert table.per_100_ml_present is True
    assert table.per_100_ml_headers == ["PER 100 ML"]
    assert "Per 100 g" not in table.per_100_g_headers


def test_serving_basis_detection_is_conservative():
    extraction = {"nutrition_tables": [{
        "column_count": 3,
        "header_row_count": 1,
        "rows": [
            ["Nutrient", "Per Serving", "Servings per pack"],
            ["Energy", "2 kcal", "30"],
        ],
    }]}
    table = extract_label_facts(_label(), extraction).nutrition.tables[0]
    assert table.serving_basis_present is True
    assert table.serving_basis_headers == ["Per Serving"]


def test_rda_column_detection_is_conservative():
    extraction = {"nutrition_tables": [{
        "column_count": 4,
        "header_row_count": 1,
        "rows": [
            ["Nutrients", "Per 100 g", "Per Serving", "*% RDA Per Serving"],
            ["Energy", "363.63 kcal", "2.00 kcal", "0.10%"],
        ],
    }]}
    facts = extract_label_facts(_label(), extraction)
    table = facts.nutrition.tables[0]
    assert table.rda_present is True
    assert table.rda_headers == ["*% RDA Per Serving"]
    assert table.per_100_g_present is True
    assert table.serving_basis_present is True
    assert "completeness" in " ".join(facts.nutrition.limitations)


def test_page_and_coordinates_are_preserved():
    extraction = {"nutrition_tables": [{
        "title": "Nutrition Information",
        "column_count": 2,
        "header_row_count": 1,
        "status": "ok",
        "page_number": 2,
        "bbox": [1, 2, 30, 40],
        "rows": [["Nutrient", "Amount"], ["Energy", "20 kcal"]],
    }]}
    label = _label(elements=[
        _element("ing-1", "ingredients", "Sea buckthorn oil", page=3, bbox=[5, 6, 7, 8]),
    ])
    facts = extract_label_facts(label, extraction)
    assert facts.ingredients.declarations[0].trace.page_number == 3
    assert facts.ingredients.declarations[0].trace.bbox == [5, 6, 7, 8]
    assert facts.ingredients.declarations[0].trace.panel_name == "primary"
    table = facts.nutrition.tables[0]
    assert table.page_number == 2
    assert table.bbox == [1.0, 2.0, 30.0, 40.0]
    assert table.trace.page_number == 2
    assert table.trace.bbox == [1.0, 2.0, 30.0, 40.0]
    assert table.trace.source_identifier == "nutrition_tables:0"


def test_missing_coordinates_stay_unavailable():
    extraction = {
        "primary_label_content": [{"text": "Prime Sea Buckthorn", "page_number": 4, "content_type": "text"}],
        "nutrition_tables": [{
            "column_count": 1,
            "header_row_count": 1,
            "rows": [["Nutrient"], ["Energy"]],
        }],
    }
    facts = extract_label_facts(_label(), extraction)
    assert facts.product_name.status == ProductNameFactStatus.CANDIDATE
    assert facts.product_name.trace.page_number == 4
    assert facts.product_name.trace.bbox is None
    assert facts.product_name.trace.panel_name == "primary"
    assert facts.product_name.front_of_pack is None
    assert facts.nutrition.tables[0].bbox is None
    assert facts.nutrition.tables[0].page_number is None
    assert "Coordinates were unavailable." in facts.nutrition.tables[0].limitations


def test_extract_label_facts_does_not_mutate_inputs():
    extraction = {"nutrition_tables": [{
        "column_count": 2,
        "header_row_count": 1,
        "rows": [["Nutrient", "Per 100 g"], ["Energy", "20 kcal"]],
    }]}
    label = _label(
        product_name="Daily Nutrient Capsules",
        elements=[_element("ing-1", "ingredients", "Blend (tocopherol, ascorbyl palmitate)")],
    )
    before_label = label.model_dump()
    before_extraction = copy.deepcopy(extraction)
    before_interpretation = interpret_label(label, extraction).model_dump()
    first = extract_label_facts(label, extraction)
    second = extract_label_facts(label, extraction)
    assert label.model_dump() == before_label
    assert extraction == before_extraction
    assert interpret_label(label, extraction).model_dump() == before_interpretation
    assert first.model_dump() == second.model_dump()
