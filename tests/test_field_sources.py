from labelguard.extraction.field_sources import address_regions, apply_field_sources
from labelguard.report.extraction_sheet import extraction_rows
from labelguard.schemas import Block, ExtractedLabel, Region


def test_address_words_stay_out_of_the_nutrition_column():
    words = [
        Block("Manufactured", 10, 10, 40, 14, page=1),
        Block("by:", 42, 10, 52, 14, page=1),
        Block("Example", 54, 10, 80, 14, page=1),
        Block("Foods,", 82, 10, 100, 14, page=1),
        Block("Plot", 10, 18, 24, 22, page=1),
        Block("No.", 26, 18, 36, 22, page=1),
        Block("3D,", 38, 18, 48, 22, page=1),
        Block("Industrial", 50, 18, 80, 22, page=1),
        Block("Area,", 82, 18, 100, 22, page=1),
        Block("Energy", 400, 12, 430, 16, page=1),
        Block("12.18", 440, 12, 460, 16, page=1),
        Block("kcal", 462, 12, 480, 16, page=1),
    ]
    regions = address_regions(words)
    assert regions
    assert regions[0].panel == "address"
    assert "Plot No. 3D" in regions[0].text
    assert "kcal" not in regions[0].text


def test_vision_keeps_two_rda_columns_and_the_box_reader_amount():
    label = ExtractedLabel(
        regions=[
            Region(
                content_type="nutrition",
                text="Energy | 12.18 kcal",
                nutrition_rows=[{"nutrient": "Energy", "amount": "12.18", "unit": "kcal", "rda": "0.61"}],
            )
        ]
    )
    document = {
        "pages": [
            {
                "page_number": 1,
                "tables": [
                    {
                        "columns": ["Nutrients", "Per Serving", "%RDA* Per Serving"],
                        "rows": [
                            {"cells": [{"text": "Energy"}, {"text": "12.18 kcal"}, {"text": "** 0.61%"}]},
                            {"cells": [{"text": "Protein"}, {"text": "0.01 g"}, {"text": "0.04% 0.02%"}]},
                            {"cells": [{"text": "Fat"}, {"text": "0.00 g"}, {"text": "** 0.00%"}]},
                            {"cells": [{"text": "Sodium"}, {"text": "1.62 mg"}, {"text": "0.08% 0.08%"}]},
                        ],
                    }
                ],
            }
        ]
    }
    # The label only carries Energy, so give the other rows too.
    label.regions[0].nutrition_rows.extend(
        [
            {"nutrient": "Protein", "amount": "0.01", "unit": "g", "rda": "0.04"},
            {"nutrient": "Fat", "amount": "0.00", "unit": "g", "rda": "0.00"},
            {"nutrient": "Sodium", "amount": "1.62", "unit": "mg", "rda": "0.08"},
        ]
    )
    vision = {
        "rows": [
            {
                "nutrient": "Energy",
                "columns": [
                    {"name": "In Children (7-9 years)", "rda": "**"},
                    {"name": "In Adults (18 years & Above)", "rda": "0.61%"},
                ],
            },
            {
                "nutrient": "Protein",
                "columns": [
                    {"name": "In Children (7-9 years)", "rda": "0.04%"},
                    {"name": "In Adults (18 years & Above)", "rda": "0.02%"},
                ],
            },
            {
                "nutrient": "Fat",
                "columns": [
                    {"name": "In Children (7-9 years)", "rda": "**"},
                    {"name": "In Adults (18 years & Above)", "rda": "0.00%"},
                ],
            },
            {
                "nutrient": "Sodium",
                "columns": [
                    {"name": "In Children (7-9 years)", "rda": "0.08%"},
                    {"name": "In Adults (18 years & Above)", "rda": "0.08%"},
                ],
            },
        ]
    }
    apply_field_sources(label, document, [], [vision])
    energy = label.regions[0].nutrition_rows[0]
    assert energy["amount"] == "12.18"
    assert energy["rda_columns"][0]["value"] == "**"
    assert energy["rda_columns"][1]["value"] == "0.61%"
    energy_row = next(row[1] for row in extraction_rows(label) if row[1].startswith("Energy:"))
    assert energy_row == "Energy: 12.18 kcal, In Children (7-9 years) **, In Adults (18 years & Above) 0.61% RDA"
