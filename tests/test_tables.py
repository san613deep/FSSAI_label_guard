from labelguard.extraction.layout import layout_regions
from labelguard.extraction.tables import parse_nutrition_rows
from labelguard.schemas import Block


def test_nutrition_row_stays_together_and_mrp_stays_apart():
    blocks = [
        Block("Nutritional Information", 10, 10, 180, 22),
        Block("Energy", 10, 30, 70, 42),
        Block("45 kcal", 140, 30, 200, 42),
        Block("2%", 220, 30, 250, 42),
        Block("Protein", 10, 48, 70, 60),
        Block("1.2 g", 140, 48, 190, 60),
        Block("Ingredients", 10, 100, 110, 112),
        Block("Sugar", 10, 120, 60, 132),
        Block("MRP", 300, 100, 340, 112),
        Block("Rs. 100", 300, 120, 370, 132),
    ]
    regions, _artwork = layout_regions(blocks, 400, page_number=1, source="native")
    nutrition = next(region for region in regions if region.content_type == "nutrition")
    assert nutrition.nutrition_rows[0]["nutrient"] == "Energy"
    assert nutrition.nutrition_rows[0]["amount"] == "45"
    assert nutrition.nutrition_rows[0]["unit"] == "kcal"
    assert nutrition.nutrition_rows[0]["rda"] == "2"
    ingredients = next(region for region in regions if region.content_type == "ingredients")
    assert "Sugar" in ingredients.text
    assert "MRP" not in ingredients.text
    assert "100" not in ingredients.text


def test_parse_nutrition_line():
    rows = parse_nutrition_rows(["Energy | 45 kcal | 2%"])
    assert rows == [{"nutrient": "Energy", "amount": "45", "unit": "kcal", "rda": "2"}]


def test_a_wrapped_botanical_name_stays_one_nutrition_row():
    rows = parse_nutrition_rows(
        [
            "Energy | 8.40 kcal",
            "Boswellia serrata gum",
            "resin extract | 100.00 mg",
            "Rosehip extract | 100.00 mg",
        ]
    )
    names = [row["nutrient"] for row in rows]
    assert "Boswellia serrata gum resin extract" in names
    assert "resin extract" not in names
    assert "Energy" in names
    assert "Rosehip extract" in names
