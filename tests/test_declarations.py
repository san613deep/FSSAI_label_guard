from openpyxl import load_workbook

from labelguard.analysis.checks import run_checks
from labelguard.report.declarations import RETAIN, SCIENTIFIC
from labelguard.report.excel import write_workbook
from labelguard.schemas import ExtractedLabel, Region, ReviewSummary


def _label(*regions: Region, name: str = "Example") -> ExtractedLabel:
    return ExtractedLabel(product_name=name, page_count=1, regions=list(regions))


def _outcomes(label: ExtractedLabel, category: str = "nutraceutical") -> dict:
    return {item.check_id: item for item in run_checks(label, category)}


def test_a_complete_label_stays_low_and_quotes_the_printed_values():
    label = _label(
        Region("ingredients", "Ingredients: vitamin C 65 mg, rosehip extract."),
        Region(
            "nutrition",
            "Serving size: 1 tablet (1.6 g).",
            nutrition_rows=[{"nutrient": "Vitamin C", "amount": "65", "unit": "mg", "rda": "100"}],
        ),
        Region(
            "manufacturer",
            "Manufactured by: Example Foods, 12 Industrial Road, Phase II, Solan 173025.",
        ),
        Region("consumer_care", "Customer care 18001023424 info@example.com"),
        Region("usage", "Recommended usage: One tablet daily after meals."),
        Region("warning", "This product is not intended to diagnose, treat, cure or prevent any disease."),
    )
    outcomes = _outcomes(label)
    assert outcomes["verify_scientific"].risk == "Low"
    assert outcomes["verify_ingredients"].risk == "Low"
    assert "vitamin C 65 mg" in outcomes["verify_ingredients"].evidence
    assert outcomes["verify_nutrition"].risk == "Low"
    assert "65 mg, 100% RDA" in outcomes["verify_nutrition"].evidence
    assert "1 tablet (1.6 g)" in outcomes["verify_nutrition"].evidence.lower()
    assert outcomes["verify_address"].risk == "Low"
    assert outcomes["verify_contact"].risk == "Low"
    assert "18001023424" in outcomes["verify_contact"].evidence
    assert outcomes["verify_usage"].risk == "Low"
    assert "One tablet daily" in outcomes["verify_usage"].evidence
    assert outcomes["verify_disclaimers"].risk == "Low"
    assert "not intended to diagnose" in outcomes["verify_disclaimers"].evidence.lower()
    for check_id in (
        "verify_scientific",
        "verify_ingredients",
        "verify_nutrition",
        "verify_address",
        "verify_contact",
        "verify_usage",
        "verify_disclaimers",
    ):
        assert outcomes[check_id].status == "verification"


def test_missing_fields_raise_the_section_and_a_general_food_without_usage_stays_low():
    label = _label(Region("general", "Example tea."))
    supplement = _outcomes(label, "nutraceutical")
    ordinary = _outcomes(label, "general_packaged_food")
    assert supplement["verify_ingredients"].risk == "High"
    assert "not read" in supplement["verify_ingredients"].deficiency.lower()
    assert supplement["verify_nutrition"].risk == "Moderate"
    assert supplement["verify_address"].risk == "High"
    assert supplement["verify_contact"].risk == "Moderate"
    assert supplement["verify_usage"].risk == "Moderate"
    assert ordinary["verify_usage"].risk == "Low"
    assert supplement["verify_disclaimers"].risk == "Low"
    assert supplement["verify_scientific"].risk == "Low"
    assert supplement["verify_scientific"].status == "verification"


def test_two_serving_sizes_are_a_moderate_mismatch():
    label = _label(
        Region("nutrition", "Serving size: 1 tablet. Serving size: 2 tablets."),
        Region(
            "nutrition",
            "",
            nutrition_rows=[{"nutrient": "Energy", "amount": "8.40", "unit": "kcal", "rda": "0.42"}],
        ),
    )
    finding = _outcomes(label)["verify_nutrition"]
    assert finding.risk == "Moderate"
    assert "more than one serving size" in finding.deficiency.lower()
    assert "1 tablet" in finding.evidence.lower()
    assert "2 tablets" in finding.evidence.lower()


def test_workbook_prints_every_section_with_a_verify_note_even_without_other_findings(tmp_path):
    label = _label(
        Region("ingredients", "Ingredients: rosehip extract, ginger extract."),
        Region(
            "nutrition",
            "Serving size: 2 tablets (2.45 g).",
            nutrition_rows=[{"nutrient": "Carbohydrate", "amount": "2.10", "unit": "g", "rda": ""}],
        ),
        Region("manufacturer", "Manufactured by: Example Foods, Plot 12, Industrial Area, Solan 173025."),
        Region("usage", "Recommended usage: Two tablets twice daily."),
        Region("warning", "Wastage shall not guarantee the quantity or authenticity of the product."),
    )
    summary = ReviewSummary(
        product_name="Example",
        product_category="nutraceutical",
        category_label="Nutraceutical",
        regulations_reviewed=[],
        artwork_excluded=[],
        model_note="",
        disclaimer="Not a certificate of compliance.",
        findings=[],
    )
    path = write_workbook(tmp_path / "review.xlsx", summary, label=label)
    sheet = load_workbook(path)["Declarations"]
    text = "\n".join(
        " ".join(str(cell or "") for cell in row)
        for row in sheet.iter_rows(values_only=True)
    )
    for title in (
        "Scientific verification",
        "Ingredients",
        "Nutrition table",
        "Manufacturer address",
        "Contact number",
        "Recommended usage",
        "Disclaimers and policy warnings",
    ):
        assert title in text
    assert "Verify it" in text
    assert RETAIN in text
    assert SCIENTIFIC in text
    assert "rosehip extract" in text
    assert "2.10 g" in text
    assert "2 tablets (2.45 g)" in text.lower()
    assert "Wastage shall not guarantee" in text
    assert "173025" in text


def test_a_disclaimer_stops_before_the_next_heading():
    label = _label(
        Region(
            "warning",
            "KEEP IN A COOL, DARK AND DRY PLACE Marketed by: Example Foods, Solan 173025. "
            "The product can be returned as per the Product Return Policy of Example Foods Pvt. Ltd.",
        )
    )
    evidence = _outcomes(label)["verify_disclaimers"].evidence
    assert "KEEP IN A COOL, DARK AND DRY PLACE" in evidence
    assert "Marketed by" not in evidence
    assert "Pvt. Ltd" in evidence
