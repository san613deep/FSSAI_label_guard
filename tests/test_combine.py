from labelguard.extraction.combine import fill_gaps
from labelguard.schemas import ExtractedLabel, Region


def test_another_source_fills_a_missing_nutrient_and_does_not_replace_the_serving_amount():
    base = ExtractedLabel(
        product_name="Coenzyme Q10 capsules",
        regions=[
            Region(
                content_type="nutrition",
                text="Energy | 3.16 kcal",
                nutrition_rows=[{"nutrient": "Energy", "amount": "3.16", "unit": "kcal", "rda": "0.16"}],
            )
        ],
    )
    extras = [
        Region(
            content_type="nutrition",
            text="Energy 511.33 kcal\nZinc 5 mg",
            source="tesseract",
            nutrition_rows=[
                {"nutrient": "Energy", "amount": "511.33", "unit": "kcal", "rda": ""},
                {"nutrient": "Zinc", "amount": "5", "unit": "mg", "rda": ""},
            ],
        ),
        Region(
            content_type="nutrition",
            text="Zinc 15 mg",
            source="vision",
            nutrition_rows=[{"nutrient": "Zinc", "amount": "15", "unit": "mg", "rda": ""}],
        ),
    ]
    label = fill_gaps(base, extras)
    rows = [row for region in label.regions for row in region.nutrition_rows]
    assert rows[0] == {"nutrient": "Energy", "amount": "3.16", "unit": "kcal", "rda": "0.16"}
    assert rows[1]["nutrient"] == "Zinc"
    assert rows[1]["amount"] == "5"
    assert label.product_name == "Coenzyme Q10 capsules"


def test_a_nutrition_heading_does_not_replace_a_real_product_name():
    base = ExtractedLabel(product_name="Stevia", regions=[])
    extras = [Region(content_type="product_name", text="Nutrients NOT FOR MEDICINAL USE")]
    assert fill_gaps(base, extras).product_name == "Stevia"


def test_a_missing_product_name_can_come_from_another_source():
    extras = [Region(content_type="product_name", text="Coenzyme Q10 capsules", source="vision")]
    assert fill_gaps(ExtractedLabel(), extras).product_name == "Coenzyme Q10 capsules"
