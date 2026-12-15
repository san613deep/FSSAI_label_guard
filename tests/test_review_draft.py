import json

from labelguard.analysis.checks import CheckOutcome, run_checks
from labelguard.analysis.review import _finding_from_outcome, build_findings
from labelguard.schemas import ExtractedLabel, Provision, Region


class FakeClient:
    def chat(self, model, prompt, images=None, json_mode=True):
        return json.dumps(
            {
                "findings": [
                    {
                        "check_id": "fssai_licence",
                        "deficiency": "The licence number is absent.",
                        "suggested_wording": "Add licence 99999111119999.",
                        "corrective_action": "Use the certificate.",
                        "rationale": "A licence number is required.",
                        "provision_ids": ["real-1", "fake-9"],
                    }
                ]
            }
        )


def test_review_keeps_artwork_fields_at_moderate():
    outcome = CheckOutcome(
        check_id="batch",
        element="Batch or lot identification",
        status="deficiency",
        risk="High",
        evidence="Batch",
        topics=["batch"],
        query="lot number batch number",
        deficiency="The batch heading has no code.",
        suggested_wording="Print the batch code.",
        corrective_action="Confirm the code.",
        rationale="The local check proposed High.",
    )
    finding = _finding_from_outcome(outcome, {}, ([], ""), {}, "Batch No.", {}, "")
    assert finding is not None
    assert finding.risk_category == "Moderate"


def test_ingredient_finding_cites_the_health_supplement_standard():
    label = ExtractedLabel(
        product_name="Example",
        regions=[Region("ingredients", "Zinc (as Zinc picolinate).")],
    )
    outcomes = run_checks(label, "health_supplement")
    advertising = Provision(
        id="ads-1",
        regulation_name="Food Safety and Standards (Advertising and Claims) Regulations, 2018",
        provision_ref="5. Nutrition claims",
        text="A nutrition claim shall not be misleading.",
        source_file="claims.pdf",
        page=3,
        categories=["health_supplement"],
        topics=["ingredients", "nutrition", "claims"],
        role="operative",
    )
    standard = Provision(
        id="hs-1",
        regulation_name="Food Safety and Standards (Health Supplements, Nutraceuticals, Food for Special Dietary Use, Food for Special Medical Purpose, Functional Food and Novel Food) Regulations, 2016",
        provision_ref="Schedule I, Zinc",
        text="Zinc sulphate is a permitted mineral source.",
        source_file="nutraceutical.pdf",
        page=40,
        categories=["health_supplement"],
        topics=["ingredients", "health_supplement"],
        role="operative",
    )
    findings, _, _ = build_findings(
        label, "health_supplement", outcomes, [advertising, standard], client=None, review_model=None
    )
    mineral = next(item for item in findings if item.label_element == "Mineral form")
    assert "Health Supplements" in mineral.applicable_regulation
    assert "Advertising" not in mineral.applicable_regulation


def test_model_citation_outside_the_store_is_rejected(tmp_path):
    label = ExtractedLabel(
        product_name="Example",
        regions=[Region("ingredients", "Ingredients: water")],
    )
    outcomes = run_checks(label, "general_packaged_food")
    provision = Provision(
        id="real-1",
        regulation_name="Labelling Regulations",
        provision_ref="5. Licence number",
        text="Every package shall carry the FSSAI licence number.",
        source_file="labelling.pdf",
        page=4,
        categories=["all"],
        topics=["licence"],
        role="operative",
    )
    findings, note, regulations = build_findings(
        label,
        "general_packaged_food",
        outcomes,
        [provision],
        client=FakeClient(),
        review_model="fake",
    )
    licence = next(item for item in findings if item.label_element == "FSSAI licence number")
    assert licence.provision_ids == ["real-1"]
    assert "fake-9" not in licence.reference
    assert "Verification required" in licence.reference
    assert "99999111119999" not in licence.suggested_wording
    assert "Labelling Regulations" in licence.applicable_regulation
    assert regulations == ["Labelling Regulations"]
    assert "fake" in note


def test_rda_and_varied_diet_citations_stay_on_those_subjects():
    rda = CheckOutcome(
        check_id="rda_footnote",
        element="RDA footnote basis",
        status="deficiency",
        risk="Low",
        evidence="Percent RDA is based on ICMR 2020 and the Labelling and Display Regulations.",
        topics=["nutrition"],
        query="per serve percentage contribution to Recommended Dietary Allowance calculated on the basis",
        deficiency="Two RDA bases are not assigned to markers.",
        suggested_wording="Assign each marker to one basis.",
        corrective_action="Keep each marker tied to one basis.",
        rationale="",
    )
    grammar = CheckOutcome(
        check_id="mandatory_grammar",
        element="Mandatory statement wording",
        status="deficiency",
        risk="Low",
        evidence="Product is not be used as a substitute for a varied diet.",
        topics=["health_supplement", "warning"],
        query="health supplement substitute for a varied diet",
        deficiency="The sentence drops “to”.",
        suggested_wording="not to be used as a substitute for a varied diet",
        corrective_action="Match the prescribed sentence.",
        rationale="",
    )
    advertising = Provision(
        id="ads",
        regulation_name="Food Safety and Standards (Advertising and Claims) Regulations, 2018",
        provision_ref="4. General principles",
        text="Claims shall not imply that a varied diet cannot provide nutrients.",
        source_file="claims.pdf",
        page=3,
        categories=["all"],
        topics=["nutrition", "claims", "warning"],
        role="operative",
    )
    sweetener = Provision(
        id="sweet",
        regulation_name="Food Safety and Standards (Labelling and Display) Regulations, 2020",
        provision_ref="Schedule-II, Declaration for sweeteners",
        text="This contains sucralose. Not recommended for children.",
        source_file="labelling.pdf",
        page=29,
        categories=["all"],
        topics=["warning", "nutrition"],
        role="operative",
    )
    basis = Provision(
        id="basis",
        regulation_name="Food Safety and Standards (Labelling and Display) Regulations, 2020",
        provision_ref="5. Labelling Requirements (part 8)",
        text="per serve percentage contribution to Recommended Dietary Allowance calculated on the basis of 2000kcal",
        source_file="labelling.pdf",
        page=30,
        categories=["all"],
        topics=["nutrition"],
        role="operative",
    )
    diet = Provision(
        id="diet",
        regulation_name="Food Safety and Standards (Health Supplements, Nutraceuticals) Regulations, 2016",
        provision_ref="6. Health supplements (part 3)",
        text="a statement that the health supplement is not to be used as a substitute for a varied diet",
        source_file="nutra.pdf",
        page=12,
        categories=["health_supplement"],
        topics=["health_supplement", "warning"],
        role="operative",
    )
    label = ExtractedLabel(product_name="Example", regions=[Region("general", rda.evidence)])
    findings, _, _ = build_findings(
        label,
        "health_supplement",
        [rda, grammar],
        [advertising, sweetener, basis, diet],
        client=None,
        review_model=None,
    )
    by_element = {item.label_element: item.applicable_regulation for item in findings}
    assert "Labelling and Display" in by_element["RDA footnote basis"]
    assert "part 8" in by_element["RDA footnote basis"]
    assert "Advertising" not in by_element["RDA footnote basis"]
    assert "varied diet" in by_element["Mandatory statement wording"].lower() or "Health Supplements" in by_element["Mandatory statement wording"]
    assert "sweetener" not in by_element["Mandatory statement wording"].lower()


def test_the_review_model_cannot_replace_the_two_printed_rda_bases():
    outcome = CheckOutcome(
        check_id="rda_footnote",
        element="RDA footnote basis",
        status="deficiency",
        risk="Low",
        evidence="ICMR 2020 guidelines for children age 7-9 years & men sedentary work. Labelling and Display Regulations, 2020 for average adult.",
        topics=["nutrition"],
        query="percent RDA basis footnote",
        deficiency="The nutrition footnote cites more than one basis for percent RDA.",
        suggested_wording="The footnote states two bases: ICMR 2020 guidelines for children age 7-9 years & men sedentary work; Labelling and Display Regulations, 2020 for average adult.",
        corrective_action="Keep each marker tied to the basis printed for it.",
        rationale="",
    )
    finding = _finding_from_outcome(
        outcome,
        {"suggested_wording": "The % RDA calculation is based on ICMR 2020 guidelines for average adult."},
        ([], ""),
        {},
        outcome.evidence,
        {},
        "",
    )
    assert "children age 7-9" in finding.suggested_wording
    assert "Labelling and Display" in finding.suggested_wording
    assert "ICMR 2020 guidelines for average adult" not in finding.suggested_wording
    assert "12.18" not in finding.existing_declaration
