from labelguard.extraction.reader_adapter import adapt_reconstruction


def test_nutrition_cells_become_key_value_pairs():
    document = {
        "source_file": "Sample.pdf",
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "text_blocks": [
                    {"classification": "CONSUMER_LABEL", "normalized_text": "VITAMIN C", "panel_id": "front"},
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "Ingredients: Ascorbic acid.",
                        "panel_id": "back",
                    },
                    {"classification": "PRODUCTION_ANNOTATION", "normalized_text": "200 mm", "panel_id": None},
                ],
                "tables": [
                    {
                        "kind": "NUTRITION_TABLE",
                        "heading_text": "Nutritional Information",
                        "columns": ["Nutrients", "Qty./Serving", "#%RDA"],
                        "rows": [
                            {
                                "cells": [
                                    {"text": "Vitamin C"},
                                    {"text": "65 mg"},
                                    {"text": "100.00"},
                                ]
                            }
                        ],
                        "notes": [],
                    }
                ],
            }
        ],
    }
    label = adapt_reconstruction(document)
    rows = [row for region in label.regions for row in region.nutrition_rows]
    assert rows == [{"nutrient": "Vitamin C", "amount": "65", "unit": "mg", "rda": "100.00"}]
    assert "ingredient" in label.consumer_text.lower()
    assert "200 mm" in label.artwork_notes
    assert label.product_name == "VITAMIN C"


def test_a_per_serving_column_is_preferred_over_per_100_g():
    document = {
        "source_file": "Sample.pdf",
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "text_blocks": [
                    {"classification": "CONSUMER_LABEL", "normalized_text": "EXAMPLE", "font_sizes": [20], "reading_order": 1},
                ],
                "tables": [
                    {
                        "kind": "NUTRITION_TABLE",
                        "heading_text": "Nutritional Information",
                        "columns": ["Nutrients", "Per 100 g", "Per Serving", "*% RDA Per Serving"],
                        "rows": [
                            {
                                "cells": [
                                    {"text": "Example Extract"},
                                    {"text": "90.90 g"},
                                    {"text": "500 mg"},
                                    {"text": "**"},
                                ]
                            }
                        ],
                    }
                ],
            }
        ],
    }
    label = adapt_reconstruction(document)
    rows = [row for region in label.regions for row in region.nutrition_rows]
    assert rows == [{"nutrient": "Example Extract", "amount": "500", "unit": "mg", "rda": ""}]


def test_a_product_name_hint_selects_the_large_matching_line_as_the_front():
    document = {
        "source_file": "Fibre.pdf",
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "text_blocks": [
                    {
                        "classification": "UNASSIGNED",
                        "normalized_text": "Fibre",
                        "font_sizes": [27],
                        "reading_order": 1,
                    },
                    {
                        "classification": "UNASSIGNED",
                        "normalized_text": "USE WITHIN 6 WEEKS AFTER OPENING THE CONTAINER",
                        "font_sizes": [7],
                        "reading_order": 2,
                    },
                    {
                        "classification": "UNASSIGNED",
                        "normalized_text": "High Fibre",
                        "font_sizes": [10],
                        "reading_order": 3,
                    },
                ],
                "tables": [],
            }
        ],
    }
    label = adapt_reconstruction(document, product_name_hint="Fibre")
    assert label.product_name == "Fibre"


def test_a_stacked_qualifier_stays_with_the_hinted_product_name():
    document = {
        "source_file": "Vitamin.pdf",
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "text_blocks": [
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "LIPOSOMAL",
                        "font_sizes": [18],
                        "bbox": [156, 152, 217, 172],
                    },
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "VITAMIN C",
                        "font_sizes": [31],
                        "bbox": [140, 167, 233, 201],
                    },
                ],
                "tables": [],
            }
        ],
    }
    label = adapt_reconstruction(document, product_name_hint="Vitamin C")
    assert label.product_name == "LIPOSOMAL VITAMIN C"


def test_display_name_prefers_the_large_title_over_a_claim():
    document = {
        "source_file": "Collagen.pdf",
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "text_blocks": [
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "Collagen",
                        "font_sizes": [29],
                        "reading_order": 2,
                    },
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "CONTAIN NON-CALORIC SWEETENER",
                        "font_sizes": [8],
                        "reading_order": 9,
                    },
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "Ingredients: Collagen peptide.",
                        "font_sizes": [6],
                        "reading_order": 10,
                    },
                ],
                "tables": [],
            }
        ],
    }
    label = adapt_reconstruction(document)
    assert label.product_name == "Collagen"


def test_a_serving_heading_glued_to_the_rda_heading_still_uses_the_serving_amount():
    document = {
        "source_file": "Sample.pdf",
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "text_blocks": [
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "Coenzyme Q10 capsules",
                        "font_sizes": [18],
                        "reading_order": 1,
                        "bbox": [10, 10, 80, 30],
                    },
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "Nutrients",
                        "font_sizes": [8],
                        "reading_order": 2,
                        "bbox": [248, 250, 280, 258],
                    },
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "Energy",
                        "font_sizes": [8],
                        "reading_order": 3,
                        "bbox": [248, 260, 280, 268],
                    },
                ],
                "tables": [
                    {
                        "kind": "NUTRITION_TABLE",
                        "heading_text": "Nutritional Information",
                        "bbox": [247, 246, 333, 327],
                        "columns": ["Nutrients", "Per 100 g", "Per Capsule *% RDA Per Serving"],
                        "rows": [
                            {
                                "cells": [
                                    {"text": "Energy^"},
                                    {"text": "511.33 kcal 3.16 kcal"},
                                    {"text": "0.16%"},
                                ]
                            },
                            {
                                "cells": [
                                    {"text": "Coenzyme Q10"},
                                    {"text": "16.18 g"},
                                    {"text": "100 mg **"},
                                ]
                            },
                        ],
                    }
                ],
            }
        ],
    }
    label = adapt_reconstruction(document)
    rows = [row for region in label.regions for row in region.nutrition_rows]
    assert rows[0] == {"nutrient": "Energy", "amount": "3.16", "unit": "kcal", "rda": "0.16"}
    assert rows[1] == {"nutrient": "Coenzyme Q10", "amount": "100", "unit": "mg", "rda": ""}
    assert label.product_name == "Coenzyme Q10 capsules"


def test_loose_nutrition_facts_use_the_per_tablet_column():
    document = {
        "source_file": "Stevia.pdf",
        "page_count": 1,
        "pages": [
            {
                "page_number": 1,
                "text_blocks": [
                    {
                        "classification": "CONSUMER_LABEL",
                        "normalized_text": "Stevia",
                        "font_sizes": [20],
                        "reading_order": 1,
                    },
                    {
                        "classification": "UNASSIGNED",
                        "normalized_text": "Serving Size:1 Tablet Nutritional Facts",
                        "source_fragments": [
                            {"text": "Serving Size:", "bbox": [352, 188, 390, 195]},
                            {"text": "1 Tablet", "bbox": [392, 188, 420, 195]},
                            {"text": "Nutritional Facts", "bbox": [356, 198, 393, 206]},
                        ],
                    },
                    {
                        "classification": "UNASSIGNED",
                        "normalized_text": "Per 100 g (Approx.)",
                        "bbox": [406, 198, 443, 206],
                    },
                    {
                        "classification": "UNASSIGNED",
                        "normalized_text": "Per Tablet(Approx.)",
                        "bbox": [452, 198, 490, 206],
                    },
                    {"classification": "UNASSIGNED", "normalized_text": "Energy", "bbox": [356, 207, 372, 214]},
                    {"classification": "UNASSIGNED", "normalized_text": "421.4 kcal", "bbox": [406, 207, 429, 214]},
                    {"classification": "UNASSIGNED", "normalized_text": "0.295 kcal", "bbox": [452, 207, 475, 214]},
                ],
                "tables": [],
            }
        ],
    }
    label = adapt_reconstruction(document)
    rows = [row for region in label.regions for row in region.nutrition_rows]
    assert rows == [{"nutrient": "Energy", "amount": "0.295", "unit": "kcal", "rda": ""}]
    assert label.product_name == "Stevia"
