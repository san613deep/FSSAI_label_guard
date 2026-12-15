from openpyxl import load_workbook

from labelguard.report.excel import EXTRACTION_HEADERS, HEADERS, write_workbook
from labelguard.report.extraction_sheet import extraction_rows
from labelguard.schemas import ExtractedLabel, Finding, Region, ReviewSummary


def test_workbook_has_the_three_sheets_and_columns(tmp_path):
    finding = Finding(
        label_element="FSSAI licence number",
        applicable_regulation="Labelling Regulations, 5. Licence",
        existing_declaration="Not found on the label.",
        deficiency="The licence number was not found.",
        suggested_wording="Add the 14-digit licence number. The manufacturer must supply it.",
        corrective_action="Take the number from the licence certificate.",
        risk_category="High",
        rationale="High risk: immediate attention.",
        reference="Labelling Regulations, page 3",
        provision_ids=["labelling-compendium-r5-p3"],
    )
    summary = ReviewSummary(
        product_name="Example capsule",
        product_category="health_supplement",
        category_label="Health supplement",
        regulations_reviewed=["Food Safety and Standards (Labelling and Display) Regulations, 2020"],
        artwork_excluded=["Pantone 123 C"],
        model_note="Local model used.",
        disclaimer="Not a certificate of compliance.",
        findings=[finding],
    )
    label = ExtractedLabel(
        product_name="Example capsule",
        regions=[
            Region("ingredients", "Ingredients: sweetener [INS 955].", page=1),
            Region("veg_mark", "Vegetarian mark: green square-and-dot symbol", page=1),
            Region(
                "nutrition",
                "Serving size: 1 tablet. Vitamin C 65 mg 100",
                page=1,
                nutrition_rows=[{"nutrient": "Vitamin C", "amount": "65", "unit": "mg", "rda": "100"}],
            ),
        ],
    )
    path = write_workbook(tmp_path / "review.xlsx", summary, label=label)
    workbook = load_workbook(path)
    assert workbook.sheetnames == ["Deficiency Review", "Risk Guide", "Executive Summary", "Extraction Summary"]
    sheet = workbook["Deficiency Review"]
    assert [cell.value for cell in sheet[1]] == HEADERS
    assert sheet["A2"].value == "FSSAI licence number"
    assert sheet["G2"].value == "High"
    assert sheet.freeze_panes == "A2"
    guide = workbook["Risk Guide"]
    assert guide["A1"].value == "Risk Category / Note"
    assert guide["A2"].value == "High"
    assert guide["C2"].value
    summary_sheet = workbook["Executive Summary"]
    assert summary_sheet["A1"].value == "Item"
    assert summary_sheet["B2"].value == "Example capsule"
    assert summary_sheet["B5"].value == 1
    extracted = workbook["Extraction Summary"]
    assert [cell.value for cell in extracted[1]] == EXTRACTION_HEADERS
    fields = {row[0].value: (row[1].value, row[3].value) for row in extracted.iter_rows(min_row=2)}
    assert fields["Product name"] == ("Example capsule", "extracted, no difference")
    assert fields["Vegetarian or non-vegetarian mark"][0] == "Vegetarian mark: green square-and-dot symbol"
    assert any(row[0].value == "Nutrition" and "Vitamin C" in row[1].value for row in extracted.iter_rows(min_row=2))
    assert fields["Batch"][1] == "not found on the label"
    assert extracted.freeze_panes == "A2"


def test_address_net_quantity_and_citation_text_are_cleaned(tmp_path):
    label = ExtractedLabel(
        product_name="Example",
        regions=[
            Region(
                "manufacturer",
                "Manufactured by: Example Foods, 12 Industrial Road, Phase II, Solan 173025",
                page=1,
            ),
            Region("net_quantity", "Net Quantity: 60 Unit Tablets", page=1),
        ],
    )
    fields = {row[0]: (row[1], row[3]) for row in extraction_rows(label)}
    assert "12 Industrial Road" in fields["Manufacturer address"][0]
    assert fields["Manufacturer address"][1] == "extracted, no difference"
    assert fields["Net quantity"] == ("60 tablets", "extracted, no difference")
    spilled = ExtractedLabel(
        product_name="Example",
        regions=[
            Region(
                "ingredients",
                "Ingredients: sugar, water. NOT FOR MEDICINAL USE. Nutritional Information Energy 8 kcal "
                "Marketed by: Example Foods Batch No. Mfg. Date",
            )
        ],
    )
    spilled_fields = {row[0]: row[1] for row in extraction_rows(spilled)}
    assert spilled_fields["Ingredients"] == "sugar, water"
    assert "Energy" not in spilled_fields["Ingredients"]
    assert "Batch" not in spilled_fields["Ingredients"]
    finding = Finding(
        label_element="Example",
        applicable_regulation="Schedule VI ginseng\ufffeobtained from root",
        existing_declaration="Example",
        deficiency="Example",
        suggested_wording="Example",
        corrective_action="Example",
        risk_category="Low",
        rationale="Example",
        reference="Schedule VI ginseng\ufffeobtained from root",
    )
    summary = ReviewSummary(
        product_name="Example",
        product_category="health_supplement",
        category_label="Health supplement",
        regulations_reviewed=[],
        artwork_excluded=[],
        model_note="",
        disclaimer="Not a certificate of compliance.",
        findings=[finding],
    )
    path = write_workbook(tmp_path / "clean.xlsx", summary, label=label)
    workbook = load_workbook(path)
    citation = workbook["Deficiency Review"]["B2"].value
    assert "\ufffe" not in citation
    assert "ginsengobtained" in citation
