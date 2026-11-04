"""Label interpretation stays read-only and does not decide compliance."""

from shared.schemas import BoundingBox, ExtractedLabel, ExtractedLabelElement
from modules.compliance_engine.label_interpretation import (
    IngredientClassification,
    NameStatus,
    interpret_label,
)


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
        "label_id": "LABEL-1",
        "file_name": "sample.pdf",
        "product_name": None,
        "elements": [],
    }
    values.update(overrides)
    return ExtractedLabel(**values)


def test_existing_product_name_is_used_directly():
    result = interpret_label(_label(product_name="Daily Nutrient Capsules"))
    assert result.product_name.status == NameStatus.CONFIRMED
    assert result.product_name.text == "Daily Nutrient Capsules"
    assert result.product_name.source.origin == "extracted"
    assert result.product_name.source.source_type == "extracted_field"


def test_empty_product_name_can_use_one_primary_candidate_or_stay_unavailable():
    unavailable = interpret_label(_label())
    assert unavailable.product_name.status == NameStatus.UNAVAILABLE
    assert unavailable.product_name.text is None

    candidate = interpret_label(_label(elements=[
        _element("name-1", "text", "Prime Sea Buckthorn", page=1, bbox=[10, 20, 80, 30]),
    ]))
    assert candidate.product_name.status == NameStatus.CANDIDATE
    assert candidate.product_name.text == "Prime Sea Buckthorn"
    assert candidate.product_name.source.page_number == 1
    assert candidate.product_name.source.bbox == [10, 20, 80, 30]
    assert candidate.product_name.source.origin == "candidate"


def test_pantone_secondary_text_is_not_a_product_name():
    result = interpret_label(_label(elements=[
        _element("art-1", "text", "PANTONE 186 C", panel="secondary"),
        _element("art-2", "text", "Final approval note", panel="secondary"),
    ]))
    assert result.product_name.status == NameStatus.UNAVAILABLE
    assert result.product_name.text is None


def test_single_ingredient_declaration():
    result = interpret_label(_label(elements=[
        _element("ing-1", "ingredients", "Ingredients: Sea buckthorn oil"),
    ]))
    assert result.ingredients.classification == IngredientClassification.SINGLE
    assert result.ingredients.legal_exemption_applied is False
    assert result.ingredients.declarations[0].original_text == "Ingredients: Sea buckthorn oil"
    assert result.ingredients.declarations[0].parts == ["Sea buckthorn oil"]


def test_multiple_ingredient_declaration():
    result = interpret_label(_label(elements=[
        _element("ing-1", "ingredients", "Sea buckthorn oil, vitamin E, zinc"),
    ]))
    assert result.ingredients.classification == IngredientClassification.MULTIPLE
    assert result.ingredients.declarations[0].parts == ["Sea buckthorn oil", "vitamin E", "zinc"]
    assert result.ingredients.legal_exemption_applied is False


def test_commas_inside_parentheses_stay_one_ingredient():
    text = "Blend (tocopherol, ascorbyl palmitate)"
    result = interpret_label(_label(elements=[_element("ing-1", "ingredients", text)]))
    assert result.ingredients.classification == IngredientClassification.SINGLE
    assert result.ingredients.declarations[0].parts == [text]
    assert result.ingredients.declarations[0].original_text == text


def test_ambiguous_ingredient_text_is_unknown():
    trailing = interpret_label(_label(elements=[_element("ing-1", "ingredients", "Sea buckthorn oil,")]))
    conjunction = interpret_label(_label(elements=[_element("ing-1", "ingredients", "honey and lemon")]))
    unclosed = interpret_label(_label(elements=[_element("ing-1", "ingredients", "oil (vitamin E")]))
    assert trailing.ingredients.classification == IngredientClassification.UNKNOWN
    assert conjunction.ingredients.classification == IngredientClassification.UNKNOWN
    assert unclosed.ingredients.classification == IngredientClassification.UNKNOWN
    assert trailing.ingredients.declarations[0].original_text == "Sea buckthorn oil,"
    assert trailing.ingredients.legal_exemption_applied is False


def test_structured_nutrition_rows_keep_separate_columns():
    extraction = {
        "nutrition_tables": [{
            "title": "Nutrition Information",
            "page_number": 2,
            "column_count": 3,
            "header_row_count": 1,
            "status": "ok",
            "bbox": [1, 2, 3, 4],
            "rows": [
                ["Nutrient", "Per 100 g", "Per serving"],
                ["Energy", "20 kcal", ""],
            ],
        }],
    }
    label = _label(elements=[_element("nut-1", "nutrition_table", "Nutrient | Per 100 g | Per serving\nEnergy | 20 kcal | ")])
    result = interpret_label(label, extraction)
    assert result.nutrition.structured_rows_available is True
    table = result.nutrition.tables[0]
    assert table.rows == [["Nutrient", "Per 100 g", "Per serving"], ["Energy", "20 kcal", ""]]
    assert table.column_count == 3
    assert table.status == "ok"
    assert table.page_number == 2
    assert table.bbox == [1.0, 2.0, 3.0, 4.0]
    assert all(" | " not in cell for row in table.rows for cell in row)
    assert extraction["nutrition_tables"][0]["rows"][1][2] == ""


def test_nutrition_without_extraction_data_is_not_reconstructed():
    label = _label(elements=[_element("nut-1", "nutrition_table", "Energy | 20 kcal | 10 kcal")])
    result = interpret_label(label)
    assert result.nutrition.structured_rows_available is False
    assert result.nutrition.tables == []
    assert result.nutrition.flattened_element_count == 1
    assert "not split" in result.nutrition.reason


def test_interpretation_does_not_modify_the_label():
    label = _label(
        product_name="Daily Nutrient Capsules",
        elements=[_element("ing-1", "ingredients", "Sea buckthorn oil, vitamin E")],
    )
    before = label.model_dump()
    interpret_label(label)
    assert label.model_dump() == before


def test_interpretation_is_deterministic():
    label = _label(product_name="Daily Nutrient Capsules", elements=[
        _element("ing-1", "ingredients", "Blend (tocopherol, ascorbyl palmitate)"),
    ])
    assert interpret_label(label).model_dump() == interpret_label(label).model_dump()
