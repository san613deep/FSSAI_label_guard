from labelguard.analysis.checks import run_checks
from labelguard.schemas import ExtractedLabel, Region


def _label(*regions: Region, name: str = "Example") -> ExtractedLabel:
    return ExtractedLabel(product_name=name, page_count=1, regions=list(regions))


def test_a_botanical_name_without_the_author_letter_is_not_a_finding():
    label = _label(Region("ingredients", "Ingredients: Curcuma longa rhizome extract, Piper nigrum fruit extract."))
    outcomes = {item.check_id: item for item in run_checks(label, "nutraceutical")}
    assert "botanical_name" not in outcomes


def test_a_printed_author_that_contradicts_the_schedule_is_a_finding():
    label = _label(Region("ingredients", "Ingredients: Curcuma longa Roxb. rhizome extract."))
    outcomes = {item.check_id: item for item in run_checks(label, "nutraceutical")}
    assert outcomes["botanical_name"].risk == "Moderate"
    assert "Curcuma Longa" in outcomes["botanical_name"].evidence


def test_extract_rows_without_a_nutrition_table_are_not_a_placement_finding():
    label = _label(
        Region(
            "nutrition",
            "",
            nutrition_rows=[
                {"nutrient": "resin extract", "amount": "100", "unit": "mg", "rda": ""},
                {"nutrient": "Rosehip extract", "amount": "100", "unit": "mg", "rda": ""},
            ],
        )
    )
    outcomes = {item.check_id: item for item in run_checks(label, "nutraceutical")}
    assert "nutrition_placement" not in outcomes


def test_duration_inside_the_nutrition_table_is_a_finding():
    label = _label(
        Region(
            "nutrition",
            "Duration of Usage: Depends upon the physiological condition of the individual.",
            nutrition_rows=[{"nutrient": "Energy", "amount": "8.40", "unit": "kcal", "rda": "0.42"}],
        )
    )
    outcomes = {item.check_id: item for item in run_checks(label, "nutraceutical")}
    assert outcomes["vague_duration"].risk == "Moderate"
    assert "nutrition table" in outcomes["vague_duration"].deficiency.lower()


def test_an_extract_amount_outside_the_table_is_a_placement_finding():
    label = _label(
        Region(
            "nutrition",
            "",
            nutrition_rows=[{"nutrient": "Energy", "amount": "8.40", "unit": "kcal", "rda": "0.42"}],
        ),
        Region("claims", "Boswellia serrata extract 100 mg in every serving."),
    )
    outcomes = {item.check_id: item for item in run_checks(label, "nutraceutical")}
    assert outcomes["nutrition_placement"].risk == "Moderate"
    assert "Boswellia" in outcomes["nutrition_placement"].evidence


def test_an_extract_row_in_the_nutrition_table_is_not_a_separate_extract():
    label = _label(
        Region(
            "nutrition",
            "",
            nutrition_rows=[
                {"nutrient": "Energy", "amount": "8.40", "unit": "kcal", "rda": "0.42"},
                {"nutrient": "Protein", "amount": "0", "unit": "g", "rda": "0"},
                {"nutrient": "Boswellia serrata gum resin extract", "amount": "100", "unit": "mg", "rda": ""},
            ],
        )
    )
    outcomes = {item.check_id: item for item in run_checks(label, "nutraceutical")}
    assert "nutrition_placement" not in outcomes
