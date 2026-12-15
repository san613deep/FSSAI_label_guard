from labelguard.analysis.grammar import flag_grammar
from labelguard.extraction.structure import build_structured_summary, sections_from_vision_payload
from labelguard.extraction.vision import PROMPT, load_vision_payload, regions_from_vision_payload, vision_reply_warning
from labelguard.schemas import ExtractedLabel, Region


def test_vision_segments_stay_in_separate_sections():
    summary = sections_from_vision_payload(
        {
            "segments": [
                {"order": 2, "region": "ingredients_block", "text": "Inulin, guar gum."},
                {"order": 1, "region": "product_name_block", "text": "Fibre"},
                {
                    "order": 3,
                    "region": "nutrition_facts_table",
                    "text": "Nutritional information",
                    "rows": [{"nutrient": "Dietary Fiber", "per_serving": "4.98 g"}],
                    "footnote": "ICMR 2020 for children age 7-9 years.",
                },
                {"order": 4, "region": "fssai_declarations", "text": "Lic. No. 10926999000077"},
                {"order": 5, "region": "claims", "text": "High Fibre"},
                {"order": 6, "region": "barcode_area", "text": "Batch No."},
            ]
        }
    )
    assert summary["product_identity"]["product_name"] == "Fibre"
    assert summary["ingredients"] == "Inulin, guar gum."
    assert "Inulin" not in summary["product_identity"]["product_name"]
    assert "Fibre" not in summary["ingredients"]
    assert summary["nutrition"]["rows"][0]["nutrient"] == "Dietary Fiber"
    assert "4.98" not in summary["ingredients"]
    assert summary["fssai_declarations"]["licences"] == "Lic. No. 10926999000077"
    assert summary["claims"] == ["High Fibre"]
    assert summary["other"]["barcode"] == "Batch No."
    assert "Batch No." not in summary["claims"][0]


def test_the_vision_prompt_asks_for_ordered_visual_regions():
    assert "top to bottom" in PROMPT
    assert "left to right" in PROMPT
    assert "Do not mix text from two visual regions" in PROMPT
    assert "in your own words" in PROMPT
    assert "header|product_name_block|" not in PROMPT
    assert "Do not transcribe a nutrition table" in PROMPT
    assert "Do not invent nutrients" in PROMPT


def test_a_vision_segment_becomes_its_own_region():
    regions = regions_from_vision_payload(
        {"segments": [{"order": 1, "region": "ingredients_block", "text": "Inulin."}]},
        1,
    )
    assert len(regions) == 1
    assert regions[0].content_type == "ingredients"
    assert regions[0].panel == "ingredients_block"
    assert regions[0].text == "Inulin."


def test_tesseract_fills_only_an_empty_section():
    label = ExtractedLabel(
        product_name="Fibre",
        regions=[Region("ingredients", "Inulin.", source="pdf_reader")],
    )
    summary = build_structured_summary(
        label,
        vision={"product_identity": {"product_name": "Not Fibre"}, "ingredients": "Should not replace"},
        ocr_regions=[
            Region("warning", "Not for medicinal use.", source="tesseract"),
            Region("ingredients", "OCR ingredients that must not replace the list.", source="tesseract"),
        ],
    )
    assert summary["product_identity"]["product_name"] == "Fibre"
    assert summary["ingredients"] == "Inulin."
    assert summary["other"]["warnings"] == "Not for medicinal use."


def test_grammar_flags_keep_only_words_that_are_on_the_label():
    label = ExtractedLabel(
        structured_summary={"other": {"warnings": "Not for medicinal use."}, "product_identity": {}, "claims": []},
    )

    class Client:
        def chat(self, model, prompt, json_mode=True, num_predict=None):
            return (
                '{"flags":['
                '{"text":"medicinal","issue":"spelling","note":"check the spelling"},'
                '{"text":"invented phrase","issue":"grammar","note":"not on the label"}'
                "]}"
            )

    flags = flag_grammar(Client(), "qwen2.5:7b", label)
    assert flags == [{"text": "medicinal", "issue": "spelling", "note": "check the spelling"}]


def test_a_region_described_in_ordinary_words_keeps_its_type():
    regions = regions_from_vision_payload(
        {"segments": [{"order": 1, "region": "the ingredient list", "text": "Inulin, guar gum."}]},
        1,
    )
    assert regions[0].content_type == "ingredients"


def test_a_copied_region_menu_is_not_a_real_region():
    regions = regions_from_vision_payload(
        {"segments": [{"order": 1, "region": "header|ingredients_block|claims", "text": "Inulin."}]},
        1,
    )
    assert regions[0].content_type == "other"


def test_a_cut_off_vision_reply_keeps_finished_regions():
    raw = '{"segments":[{"order":1,"region":"the ingredient list","text":"Inulin.","rows":[]},{"order":2,"region":"directions","text":"Two tablets'
    payload, warning = load_vision_payload(raw, 1)
    assert warning is not None
    assert "cut off" in warning
    assert payload["segments"][0]["text"] == "Inulin."
    warning = vision_reply_warning('{"segments":[{"region":"ingredient list"', 1)
    assert warning is not None
    assert "not usable region JSON" in warning
    assert vision_reply_warning("", 1) is not None
    assert vision_reply_warning('{"segments":[{"region":"ingredient list","text":"Inulin."}]}', 1) is None
