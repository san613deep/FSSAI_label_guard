from labelguard.analysis.checks import run_checks
from labelguard.schemas import ExtractedLabel, Region


def _label(*regions: Region, name: str = "Example") -> ExtractedLabel:
    return ExtractedLabel(product_name=name, page_count=1, regions=list(regions))


def test_missing_licence_is_high_risk():
    label = _label(Region("ingredients", "Ingredients: water, sugar"))
    outcomes = {item.check_id: item for item in run_checks(label, "general_packaged_food")}
    assert outcomes["fssai_licence"].risk == "High"
    assert outcomes["fssai_licence"].status == "missing"


def test_fourteen_digit_licence_is_accepted():
    label = _label(Region("licence", "FSSAI Lic. No. 10012011000910"))
    outcomes = {item.check_id: item for item in run_checks(label, "general_packaged_food")}
    assert "fssai_licence" not in outcomes


def test_disease_disclaimer_is_not_a_claim():
    text = "This product is not intended to diagnose, treat, cure or prevent any disease."
    label = _label(Region("warning", text))
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "disease_claim" not in outcomes


def test_wrapped_disclaimer_is_not_a_disease_claim():
    text = "This product is not\nintended to diagnose, treat, cure or prevent any disease(s)."
    label = _label(Region("warning", text))
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "disease_claim" not in outcomes


def test_cure_claim_is_high_risk():
    label = _label(Region("claims", "This capsule cures diabetes."))
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert outcomes["disease_claim"].risk == "High"


def test_green_symbol_is_not_written_as_an_observation():
    label = _label(Region("veg_mark", "Vegetarian mark: green square-and-dot symbol"))
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "veg_mark" not in outcomes


def test_brown_symbol_is_not_written_as_an_observation():
    label = _label(Region("veg_mark", "Non-vegetarian mark: brown square-and-dot symbol"))
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "veg_mark" not in outcomes


def test_printed_vegetarian_word_is_not_a_finding_and_veg_capsules_are_missing():
    printed = _label(Region("general", "This food is vegetarian."))
    outcomes = {item.check_id: item for item in run_checks(printed, "general_packaged_food")}
    assert "veg_mark" not in outcomes
    capsules = _label(Region("general", "60 Veg. Capsules"))
    capsule_outcomes = {item.check_id: item for item in run_checks(capsules, "health_supplement")}
    assert capsule_outcomes["veg_mark"].status == "missing"
    assert capsule_outcomes["veg_mark"].risk == "High"


def test_square_and_dot_drawings_name_the_mark():
    from labelguard.analysis.checks import diet_marks_from_drawings

    def box(fill, x, y, size):
        return {"fill": fill, "rect": type("R", (), {"width": size, "height": size, "x0": x, "y0": y, "x1": x + size, "y1": y + size})()}

    green = (0.0, 0.65, 0.32)
    brown = (0.53, 0.23, 0.13)
    assert diet_marks_from_drawings([box(green, 10, 10, 18), box(green, 14, 14, 9)]) == {"vegetarian"}
    assert diet_marks_from_drawings([box(brown, 10, 10, 17), box(brown, 14, 14, 8.5)]) == {"non-vegetarian"}


def test_blanket_daily_claim_and_high_absorption_are_high():
    label = _label(
        Region("claims", "100% Daily Requirement. High Absorption Formula. Supports stronger immunity."),
        Region("ingredients", "Ingredients: sweetener [INS 955], quercetin."),
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert outcomes["daily_requirement_claim"].risk == "High"
    assert outcomes["absorption_claim"].risk == "High"
    assert outcomes["immunity_claim"].risk == "High"
    assert "quercetin_level" not in outcomes
    assert "additive_permission" not in outcomes
    assert "sucralose" in outcomes["sweetener_name"].deficiency.lower()


def test_ins_code_is_not_split_and_a_permitted_salt_is_not_a_finding():
    label = _label(
        Region(
            "ingredients",
            "Binding agent [INS 1201], Zinc (as Zinc Sulphate), Selenium (as Sodium selenate).",
        ),
        Region(
            "nutrition",
            "One tablet per day.",
            nutrition_rows=[
                {"nutrient": "Quercetin", "amount": "100", "unit": "mg", "rda": ""},
                {"nutrient": "Zinc", "amount": "13.2", "unit": "mg", "rda": "100"},
                {"nutrient": "Selenium", "amount": "40", "unit": "mcg", "rda": "100"},
            ],
        ),
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    from labelguard.analysis.checks import _ins_numbers

    codes = _ins_numbers("Binding agent [INS 1201], Anti-caking Agent (INS 551 & 553(iii)), Colour (INS 133 & 171).")
    assert "INS 1201" in codes
    assert "INS 120" not in codes
    assert "INS 553(iii)" in codes
    assert "INS 171" in codes
    assert "additive_permission" not in outcomes
    assert "quercetin_level" not in outcomes
    assert "mineral_form" not in outcomes


def test_permitted_additives_with_a_sweetener_warning_are_not_findings():
    label = _label(
        Region(
            "ingredients",
            "Acidity Regulator (INS 330), Colour Beet Root (INS 162), Sweeteners (INS 955 & INS 950). "
            "This product contains an admixture of Sucralose (INS 955), Acesulfame K (INS 950). "
            "Not recommended for children; pregnant or lactating women. Appropriate overages added.",
        )
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "additive_permission" not in outcomes
    assert "sweetener_name" not in outcomes
    assert "sweetener_acesulfame" not in outcomes
    assert "sweetener_admixture" not in outcomes
    assert "vitamin_overage" not in outcomes


def test_quercetin_above_the_schedule_maximum_is_a_finding():
    label = _label(
        Region("usage", "Two tablets per day."),
        Region(
            "nutrition",
            "",
            nutrition_rows=[{"nutrient": "Quercetin", "amount": "80", "unit": "mg", "rda": ""}],
        ),
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "exceeds" in outcomes["quercetin_level"].deficiency
    assert outcomes["quercetin_level"].risk == "High"


def test_a_mineral_form_outside_the_permitted_list_is_a_finding():
    label = _label(Region("ingredients", "Zinc (as Zinc picolinate)."))
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert outcomes["mineral_form"].risk == "High"


def test_schedule_iv_botanical_without_a_schedule_i_nutrient_is_high():
    label = _label(
        Region("general", "HEALTH SUPPLEMENT. Hippophae rhamnoides extract."),
        Region("ingredients", "Ingredients: Hippophae rhamnoides extract."),
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert outcomes["supplement_classification"].risk == "High"
    assert "botanical_name" not in outcomes


def test_a_schedule_i_nutrient_prevents_the_classification_finding():
    label = _label(
        Region("general", "HEALTH SUPPLEMENT. Hippophae rhamnoides L. extract. Vitamin C 65 mg."),
        Region(
            "nutrition",
            "",
            nutrition_rows=[{"nutrient": "Vitamin C", "amount": "65", "unit": "mg", "rda": "100"}],
        ),
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "supplement_classification" not in outcomes
    assert "botanical_name" not in outcomes


def test_a_named_additive_without_its_ins_number_is_moderate():
    bare = _label(Region("ingredients", "Magnesium stearate, starch."))
    named = _label(Region("ingredients", "Magnesium stearate (INS 470(iii))."))
    bare_outcomes = {item.check_id: item for item in run_checks(bare, "health_supplement")}
    named_outcomes = {item.check_id: item for item in run_checks(named, "health_supplement")}
    assert bare_outcomes["additive_ins_number"].risk == "Moderate"
    assert "additive_ins_number" not in named_outcomes


def test_a_duration_sentence_in_the_usage_instructions_is_not_a_finding():
    label = _label(
        Region(
            "usage",
            "Duration of Usage: Depends upon the physiological condition of the individual. "
            "Product is not be used as a substitute for a varied diet.",
        )
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "vague_duration" not in outcomes
    assert outcomes["mandatory_grammar"].risk == "Low"


def test_a_correct_mandatory_sentence_is_not_a_grammar_finding():
    label = _label(Region("warning", "Product is not to be used as a substitute for a varied diet."))
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "mandatory_grammar" not in outcomes


def test_absorption_and_healthy_body_claims_are_not_limited_to_four_phrases():
    label = _label(
        Region(
            "claims",
            "The peptide is easily absorbed by the body. It is the protein in healthy joints.",
        )
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert outcomes["absorption_claim"].risk == "High"
    assert "easily absorbed" in outcomes["absorption_claim"].evidence.lower()
    assert outcomes["health_claim"].risk == "Moderate"
    assert "healthy joints" in outcomes["health_claim"].evidence.lower()


def test_a_price_printed_on_the_bottle_is_not_a_blank_price():
    label = _label(
        Region("mrp", "MRP (Incl. of all taxes), Unit Sale Price (per tablet) check bottom of the bottle.")
    )
    outcomes = {item.check_id: item for item in run_checks(label, "general_packaged_food")}
    assert "blank_price" not in outcomes


def test_an_assigned_rda_footnote_is_not_a_finding():
    footnote = (
        "*% RDA (Recommended Dietary Allowance) calculation is based on ICMR 2020 "
        "guidelines for children age 7-9 years & men sedentary work. For Women, % RDA "
        "shall remain within limit. ** RDAs not established. ^% RDA based on FSS "
        "(Labelling and Display) Regulations, 2020 for average adult. AI-Adequate Intake."
    )
    label = _label(
        Region(
            "nutrition",
            "Nutritional Information Energy | 12.18 kcal | 0.61%",
            nutrition_rows=[{"nutrient": "Energy", "amount": "12.18", "unit": "kcal", "rda": "0.61"}],
        ),
        Region("general", footnote, panel="footnote"),
    )
    outcomes = {item.check_id: item for item in run_checks(label, "nutraceutical")}
    assert "rda_footnote" not in outcomes


def test_an_unassigned_pair_of_rda_bases_is_a_finding():
    footnote = "Percent RDA is based on ICMR 2020 and the Labelling and Display Regulations."
    label = _label(Region("general", footnote, panel="footnote"))
    finding = {item.check_id: item for item in run_checks(label, "nutraceutical")}["rda_footnote"]
    assert "12.18" not in finding.evidence
    assert "ICMR 2020" in finding.evidence
    assert "Labelling and Display" in finding.evidence


def test_liposomal_without_the_shell_ingredient_is_a_finding():
    named = _label(Region("ingredients", "Liposomal vitamin C (phospholipid, ascorbic acid)."))
    bare = _label(Region("ingredients", "Vitamin C – Liposomal [as L-Ascorbic Acid, Emulsifier (INS 322(i))]."))
    assert "liposomal_composition" not in {item.check_id for item in run_checks(named, "health_supplement")}
    outcomes = {item.check_id: item for item in run_checks(bare, "health_supplement")}
    assert outcomes["liposomal_composition"].risk == "High"


def test_a_blank_batch_or_date_heading_is_a_finding_and_a_filled_one_is_not():
    blank = _label(Region("general", "Batch No. Mfg. Date Use by Net Quantity 60 tablets Lic. No. 10012011000910"))
    filled = _label(Region("general", "Batch No. AB123 Mfg. Date 01/08/2026 Use by 01/08/2028"))
    blank_outcomes = {item.check_id: item for item in run_checks(blank, "health_supplement")}
    filled_outcomes = {item.check_id: item for item in run_checks(filled, "health_supplement")}
    assert blank_outcomes["batch"].status == "deficiency"
    assert blank_outcomes["batch"].risk == "Moderate"
    assert blank_outcomes["date_marking"].status == "deficiency"
    assert blank_outcomes["date_marking"].risk == "Moderate"
    assert "batch" not in filled_outcomes
    assert "date_marking" not in filled_outcomes
    borrowed = _label(Region("general", "Mfg. Date Use by 01/08/2028"))
    borrowed_outcomes = {item.check_id: item for item in run_checks(borrowed, "health_supplement")}
    assert borrowed_outcomes["date_marking"].status == "deficiency"
    before = _label(Region("general", "100 tablets Net Quantity"))
    after = _label(Region("general", "Net Quantity 100 tablets"))
    bare = _label(Region("general", "Net Quantity Lic. No. 10012011000910"))
    assert "net_quantity" not in {item.check_id for item in run_checks(before, "general_packaged_food")}
    assert "net_quantity" not in {item.check_id for item in run_checks(after, "general_packaged_food")}
    assert "net_quantity" in {item.check_id for item in run_checks(bare, "general_packaged_food")}


def test_a_blank_price_field_is_moderate_and_a_printed_amount_is_not():
    blank = _label(Region("mrp", "MRP (Incl. of all taxes). USP /Unit"))
    priced = _label(Region("mrp", "MRP Rs 499. USP Rs 8 per capsule"))
    blank_outcomes = {item.check_id: item for item in run_checks(blank, "general_packaged_food")}
    priced_outcomes = {item.check_id: item for item in run_checks(priced, "general_packaged_food")}
    assert blank_outcomes["blank_price"].risk == "Moderate"
    assert "blank_price" not in priced_outcomes


def test_a_botanical_row_inside_the_nutrition_table_is_not_a_finding():
    label = _label(
        Region(
            "nutrition",
            "",
            nutrition_rows=[
                {"nutrient": "Energy", "amount": "2", "unit": "kcal", "rda": "0.1"},
                {"nutrient": "Sea Buckthorn Extract", "amount": "500", "unit": "mg", "rda": ""},
            ],
        )
    )
    outcomes = {item.check_id: item for item in run_checks(label, "health_supplement")}
    assert "nutrition_placement" not in outcomes


def test_an_unknown_claim_is_reviewed_and_a_permitted_claim_is_not():
    unknown = _label(Region("claims", "Supports joint comfort during the day."))
    permitted = _label(Region("claims", "This food is a source of protein."))
    banned = _label(Region("claims", "Supports stronger immunity and healthy skin."))
    disclaimer = _label(Region("warning", "This product is not intended to diagnose, treat, cure or prevent any disease."))
    stock = _label(Region("general", "The claims made are ingredient-based and depend on the formula."))
    unknown_outcomes = {item.check_id: item for item in run_checks(unknown, "nutraceutical")}
    permitted_outcomes = {item.check_id: item for item in run_checks(permitted, "general_packaged_food")}
    banned_outcomes = {item.check_id: item for item in run_checks(banned, "nutraceutical")}
    disclaimer_outcomes = {item.check_id: item for item in run_checks(disclaimer, "health_supplement")}
    stock_outcomes = {item.check_id: item for item in run_checks(stock, "nutraceutical")}
    assert unknown_outcomes["unrecognized_claim"].risk == "Moderate"
    assert "joint comfort" in unknown_outcomes["unrecognized_claim"].evidence.lower()
    assert "unrecognized_claim" not in permitted_outcomes
    assert "unrecognized_claim" not in banned_outcomes
    assert banned_outcomes["immunity_claim"].risk == "High"
    assert "unrecognized_claim" not in disclaimer_outcomes
    assert "disease_claim" not in disclaimer_outcomes
    assert "unrecognized_claim" not in stock_outcomes


def test_the_word_ingredient_is_not_an_ingredient_list():
    stock = _label(Region("general", "The claims made are ingredient-based."))
    named = _label(Region("general", "Ingredients: glucosamine sulphate, methylsulfonyl methane."))
    empty = _label(Region("ingredients", "Ingredients:"))
    stock_outcomes = {item.check_id: item for item in run_checks(stock, "nutraceutical")}
    named_outcomes = {item.check_id: item for item in run_checks(named, "nutraceutical")}
    empty_outcomes = {item.check_id: item for item in run_checks(empty, "nutraceutical")}
    assert stock_outcomes["ingredients"].status == "missing"
    assert "ingredients" not in named_outcomes
    assert empty_outcomes["ingredients"].status == "missing"


def test_a_pin_must_belong_to_the_address_block():
    addressed = _label(
        Region("manufacturer", "Manufactured by Aar Gee Formulations, Baddi, Solan 174103, Himachal Pradesh.")
    )
    spaced = _label(Region("manufacturer", "Marketed by Example Foods, Okhla, New Delhi 110 020."))
    batch_only = _label(
        Region("manufacturer", "Manufactured by Example Foods, Industrial Area."),
        Region("batch", "Batch No. 123456"),
    )
    licence_only = _label(Region("general", "FSSAI Lic. No. 10012011000910"))
    addressed_outcomes = {item.check_id: item for item in run_checks(addressed, "nutraceutical")}
    spaced_outcomes = {item.check_id: item for item in run_checks(spaced, "nutraceutical")}
    batch_outcomes = {item.check_id: item for item in run_checks(batch_only, "nutraceutical")}
    licence_outcomes = {item.check_id: item for item in run_checks(licence_only, "general_packaged_food")}
    assert "manufacturer" not in addressed_outcomes
    assert "manufacturer" not in spaced_outcomes
    assert batch_outcomes["manufacturer"].status == "invalid"
    assert licence_outcomes["manufacturer"].status == "missing"


def test_a_banned_additive_is_a_finding_and_a_permitted_code_is_not():
    banned = _label(Region("ingredients", "Ingredients: flour, flour treatment agent (INS 924a), rhodamine B."))
    named = _label(Region("ingredients", "Ingredients: oil, metanil yellow."))
    permitted = _label(Region("ingredients", "Ingredients: silicon dioxide (INS 551), colour (INS 171)."))
    banned_outcomes = {item.check_id: item for item in run_checks(banned, "general_packaged_food")}
    named_outcomes = {item.check_id: item for item in run_checks(named, "general_packaged_food")}
    permitted_outcomes = {item.check_id: item for item in run_checks(permitted, "health_supplement")}
    assert banned_outcomes["additive_permission"].risk == "High"
    assert "potassium bromate" in banned_outcomes["additive_permission"].evidence.lower()
    assert "rhodamine" in banned_outcomes["additive_permission"].evidence.lower()
    assert "metanil yellow" in named_outcomes["additive_permission"].evidence.lower()
    assert "additive_permission" not in permitted_outcomes


def test_artwork_text_is_not_treated_as_a_declaration():
    label = ExtractedLabel(
        product_name="",
        regions=[Region("artwork", "Pantone 123 C revision no 4", is_artwork=True)],
    )
    outcomes = {item.check_id: item for item in run_checks(label, "general_packaged_food")}
    assert outcomes["ingredients"].status == "missing"
