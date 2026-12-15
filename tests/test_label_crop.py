"""The vision image is the reader’s label box, at that box’s own size."""

from PIL import Image

from labelguard.extraction.vision import _consumer_crop, ground_vision_section


def test_any_consumer_box_is_cropped_instead_of_the_full_sheet(tmp_path):
    page = tmp_path / "page_001.jpg"
    Image.new("RGB", (400, 200), "white").save(page)
    document = {
        "pages": [
            {
                "page_number": 1,
                "regions": [
                    {
                        "classification": "CONSUMER_LABEL",
                        "region_id": "consumer",
                        "bbox": [100, 40, 300, 120],
                    }
                ],
            }
        ]
    }
    shot = _consumer_crop(page, document, 1, (400, 200))
    cropped = Image.open(shot)
    assert shot != page
    assert cropped.size[0] < 400
    assert cropped.size[1] < 200
    assert cropped.size[0] > 150
    assert cropped.size[1] > 60


def test_a_page_without_a_label_box_is_left_whole(tmp_path):
    page = tmp_path / "page_002.jpg"
    Image.new("RGB", (80, 40), "white").save(page)
    assert _consumer_crop(page, {"pages": [{"page_number": 2}]}, 2, (80, 40)) == page


def test_reader_text_is_promoted_when_a_heading_was_not_typed():
    from labelguard.extraction.combine import fill_gaps
    from labelguard.schemas import ExtractedLabel, Region

    label = ExtractedLabel(
        regions=[
            Region(
                "general",
                "Ingredients: Inulin, guar gum. Recommended Usage Level: One tablet per day. "
                "Marketed by: Example Foods, 12 Road, Phase II, City 110020.",
                source="pdf_reader",
            )
        ]
    )
    filled = fill_gaps(label, [])
    assert filled.text_for("ingredients") == "Inulin, guar gum"
    assert "One tablet per day" in filled.text_for("usage")
    assert "110020" in filled.text_for("manufacturer")
    assert "Phase II" in filled.text_for("manufacturer")
    grounded = ground_vision_section(
        {
            "ingredients": "Inulin, guar gum.",
            "nutrition": {"rows": [{"nutrient": "Energy", "amount": "99"}], "footnote": "invented"},
            "fssai_declarations": {
                "manufacturer": "A 69, Phase III",
                "address": "A 69, Phase III",
                "licences": "10000000000000",
            },
            "other": {"usage": "Two tablets twice daily"},
            "claims": ["Cures arthritis"],
        },
        "Ingredients: Inulin, guar gum. Two tablets twice daily. A 89, Phase II.",
    )
    assert grounded["ingredients"] == "Inulin, guar gum."
    assert grounded["other"]["usage"] == "Two tablets twice daily"
    assert grounded["nutrition"]["rows"] == []
    assert grounded["fssai_declarations"]["address"] == ""
    assert grounded["fssai_declarations"]["manufacturer"] == ""
    assert grounded["claims"] == []
