"""The classification pass keeps model text only when it is printed on the label."""

from labelguard.extraction.structured_classify import classify_label
from labelguard.schemas import ExtractedLabel, Region

LABEL = """
Veg-Glucosamine tablets
FOR ADULTS
100 Tablets
Nutritional Information
Energy 8.40 kcal
Glucosamine sulphate 1200.00 mg
Ingredients: Glucosamine sulphate potassium chloride, Methylsulfonylmethane.
Manufactured by: Aar Gee Formulations, 123A, EPIP, Phase - 1, Jharmajri, Baddi, District Solan 174103 (Himachal Pradesh) FSSAI Lic. No.10013062000235
Marketed by: Vestige Marketing Pvt. Ltd., A 89, Okhla Industrial Area, Phase II, New Delhi 110020 Lic.No.10012011000910
Recommended Usage Level: Two tablets twice daily after meals.
Duration of Usage: Depends upon the physiological condition of the individual.
This product is not intended to diagnose, treat, cure, mitigate or prevent any disease.
Batch No. Mfg. Date Use by
MRP (incl. of all taxes) USP /Unit
Supports joint comfort.
"""


class _Client:
    def __init__(self, payload: str):
        self.payload = payload

    def chat(self, model, prompt, json_mode=True, num_predict=None):
        return self.payload


def _label() -> ExtractedLabel:
    return ExtractedLabel(
        product_name="Veg-Glucosamine tablets",
        regions=[
            Region("general", LABEL, source="pdf_reader"),
            Region(
                "nutrition",
                "Energy 8.40 kcal",
                source="pdf_reader",
                nutrition_rows=[{"nutrient": "Energy", "amount": "8.40", "unit": "kcal"}],
            ),
            Region("nutrition", "Energy 99 kcal", source="vision"),
        ],
    )


def test_a_model_claim_is_kept_only_when_it_is_printed():
    label = _label()
    before = label.consumer_text
    classify_label(
        label,
        client=_Client(
            """{"claims":[
                {"text":"Supports joint comfort.","kind":"health"},
                {"text":"Cures arthritis","kind":"disease"},
                {"text":"This product is not intended to diagnose, treat, cure, mitigate or prevent any disease.","kind":"disease"}
            ],
            "usage":{"directions":"Two tablets twice daily after meals","duration":"Depends upon the physiological condition of the individual","age_groups":["adults","toddlers"],"serving_instruction":""},
            "warnings":{"text":"not on the label","storage":""},
            "parties":{
                "manufacturer_name":"Aar Gee Formulations",
                "manufacturer_address":"123A, EPIP, Phase - 1, Jharmajri, Baddi",
                "marketed_by_name":"Vestige Marketing Pvt. Ltd.",
                "marketed_by_address":"A 89, Okhla Industrial Area, Phase II, New Delhi 110020",
                "consumer_care":""
            },
            "nutrition":{"rows":[{"nutrient":"Energy","amount":"99"}]},
            "variable_fields":{"mrp":"499","batch":"AB12"}}"""
        ),
        text_model="qwen2.5:7b",
    )
    assert label.consumer_text == before
    claims = [item["text"] for item in label.classified["claims"]]
    assert claims == ["Supports joint comfort."]
    assert label.classified["nutrition"]["rows"][0]["amount"] == "8.40"
    assert label.classified["variable_fields"]["mrp"] == ""
    assert label.classified["variable_fields"]["batch"] == ""
    assert label.classified["parties"]["licences"] == ["10013062000235", "10012011000910"]
    assert "99" not in label.classified["parties"]["licences"]
    assert label.classified["parties"]["manufacturer_name"] == "Aar Gee Formulations"
    assert label.classified["usage"]["age_groups"] == ["adults"]
    assert any(item["reason"] == "not printed on the label" for item in label.classified["unclassified"])


def test_blank_artwork_fields_stay_blank_without_a_model():
    label = _label()
    classify_label(label, client=None, text_model=None)
    assert label.classified["claims"] == []
    assert label.classified["variable_fields"]["batch"] == ""
    assert label.classified["variable_fields"]["mrp"] == ""
    assert "8.40" == label.classified["nutrition"]["rows"][0]["amount"]
    assert "adults" in label.classified["usage"]["age_groups"]
    assert "Two tablets twice daily after meals" in label.classified["usage"]["directions"]
    assert "Glucosamine sulphate potassium chloride" in label.classified["ingredients"]["text"]
    assert "Nutritional" not in label.classified["ingredients"]["text"]


def test_party_lines_and_duration_are_read_from_their_own_blocks():
    label = ExtractedLabel(
        product_name="Veg-Glucosamine tablets",
        regions=[
            Region("usage", "Recommended Usage Level: Two tablets twice daily after meals.", source="pdf_reader"),
            Region(
                "general",
                "Duration of Usage: Depends upon the physiological condition of the individual.",
                source="pdf_reader",
            ),
            Region("general", "KEEP IN A COOL, DARK AND DRY PLACE", source="pdf_reader"),
            Region(
                "manufacturer",
                "Marketed by: Vestige Marketing Pvt. Ltd., A 89, Okhla Industrial Area, Phase II, New Delhi 110020",
                source="pdf_reader",
            ),
            Region(
                "manufacturer",
                "Manufactured by: Aar Gee Formulations, 123A, EPIP, Phase - 1, Jharmajri, Baddi, District Solan 174103",
                source="pdf_reader",
            ),
            Region("general", "FOR ADULTS", source="pdf_reader"),
            Region("licence", "Lic. No. 10013062000235 and 10012011000910", source="pdf_reader"),
        ],
    )
    classify_label(label, client=None, text_model=None)
    parties = label.classified["parties"]
    assert parties["manufacturer_name"] == "Aar Gee Formulations"
    assert parties["manufacturer_address"].startswith("123A, EPIP")
    assert parties["marketed_by_name"] == "Vestige Marketing Pvt. Ltd."
    assert "Okhla" in parties["marketed_by_address"]
    assert "physiological condition" in label.classified["usage"]["duration"]
    assert "Marketed by" not in label.classified["warnings"]["storage"]
    assert label.classified["claims"] == []
    assert parties["licences"] == ["10013062000235", "10012011000910"]
