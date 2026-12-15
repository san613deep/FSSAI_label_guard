"""Mandatory-field checks. Presence and risk are decided here, not by the model."""

from __future__ import annotations

import re
from dataclasses import dataclass

from labelguard.schemas import ExtractedLabel

SUPPLEMENT_CATEGORIES = {"health_supplement", "nutraceutical", "food_for_special_dietary_use"}
DISEASE_CLAIM = re.compile(
    r"\b(cures?|prevents?|treats?|diagnos(?:e|is|tic)|mitigates?)\b.{0,50}\b"
    r"(disease|cancer|diabetes|covid|infection|illness|disorder)\b",
    re.I,
)
DISCLAIMER = re.compile(
    r"not\s+(?:intended\s+)?(?:to\s+)?(?:diagnose|for medicinal)|not\s+for\s+medicinal",
    re.I,
)
LICENCE_CANDIDATE = re.compile(r"(?<!\d)(\d[\d\s-]{12,30}\d)(?!\d)")
ALLERGENS = (
    "milk",
    "soy",
    "soya",
    "nut",
    "peanut",
    "wheat",
    "gluten",
    "fish",
    "crustacean",
    "egg",
    "sesame",
)


@dataclass
class CheckOutcome:
    check_id: str
    element: str
    status: str
    risk: str
    evidence: str
    topics: list[str]
    query: str
    deficiency: str
    suggested_wording: str
    corrective_action: str
    rationale: str


def run_checks(label: ExtractedLabel, category: str) -> list[CheckOutcome]:
    text = label.consumer_text
    outcomes = [
        _product_name(label),
        _ingredients(label),
        _nutrition(label),
        _veg_mark(label, text),
        _licence(text),
        _net_quantity(text),
        _batch(text),
        _dates(text),
        _mrp(text),
        _consumer_care(text),
        _manufacturer(text),
        _allergen(text),
        _disease_claims(text),
    ]
    if category in SUPPLEMENT_CATEGORIES:
        outcomes.extend([_usage(text), _medicinal_caution(text), _rda(label)])
    outcomes.extend(_content_problems(label, text, category))
    from labelguard.analysis.label_quality import label_quality

    outcomes.extend(label_quality(label, text))
    outcomes.extend(_extraction_notes(label))
    return [item for item in outcomes if item is not None and item.status != "present"]


def _matched_phrases(text: str, pattern: str) -> list[str]:
    found: list[str] = []
    for match in re.finditer(pattern, text, re.I):
        phrase = re.sub(r"\s+", " ", match.group(0)).strip()
        if phrase.lower() not in {item.lower() for item in found}:
            found.append(phrase)
    return found


def has_phrase(text: str, phrase: str) -> bool:
    if re.search(re.escape(phrase), text, re.I):
        return True
    compact_phrase = re.sub(r"[^a-z0-9]", "", phrase.lower())
    compact_text = re.sub(r"[^a-z0-9]", "", text.lower())
    return bool(compact_phrase) and compact_phrase in compact_text


def find_licence_numbers(text: str) -> list[str]:
    found: list[str] = []
    for match in LICENCE_CANDIDATE.finditer(text):
        digits = re.sub(r"\D", "", match.group(1))
        if len(digits) == 14 and digits not in found:
            found.append(digits)
    return found


def _quote(text: str, limit: int = 400) -> str:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


# Batch, date, and price are often blank on artwork and filled at print time.
# They stay at the middle severity. The review step uses this same function.
ARTWORK_FIELD = {"batch", "date_marking", "blank_price"}
MANDATORY_DECLARATION = {"mrp"}


def severity_for(check_id: str, proposed: str) -> str:
    """Assign High, Moderate, or Low from the kind of check, not from a fixed string."""
    if check_id in ARTWORK_FIELD:
        return "Moderate"
    if check_id in MANDATORY_DECLARATION:
        return "High"
    if check_id.startswith("extraction_"):
        return "Low"
    if proposed in {"High", "Moderate", "Low"}:
        return proposed
    return "Moderate"


def _missing(
    check_id: str,
    element: str,
    risk: str,
    topics: list[str],
    query: str,
    deficiency: str,
    suggestion: str,
    action: str,
    evidence: str = "Not found on the label.",
) -> CheckOutcome:
    risk = severity_for(check_id, risk)
    return CheckOutcome(
        check_id=check_id,
        element=element,
        status="missing",
        risk=risk,
        evidence=evidence,
        topics=topics,
        query=query,
        deficiency=deficiency,
        suggested_wording=suggestion,
        corrective_action=action,
        rationale=f"The local check did not find this declaration in the consumer label text. The risk is {risk}.",
    )


def _present_issue(
    check_id: str,
    element: str,
    risk: str,
    topics: list[str],
    query: str,
    evidence: str,
    deficiency: str,
    suggestion: str,
    action: str,
    status: str = "invalid",
) -> CheckOutcome:
    risk = severity_for(check_id, risk)
    return CheckOutcome(
        check_id=check_id,
        element=element,
        status=status,
        risk=risk,
        evidence=_quote(evidence),
        topics=topics,
        query=query,
        deficiency=deficiency,
        suggested_wording=suggestion,
        corrective_action=action,
        rationale=f"The local check found text that needs correction or verification. The risk is {risk}.",
    )


def _product_name(label: ExtractedLabel) -> CheckOutcome | None:
    if label.product_name.strip():
        return None
    return _missing(
        "product_name",
        "Product name",
        "High",
        ["product_name"],
        "name of the food declaration on the label",
        "The product name was not identified on the consumer label.",
        "State the name of the food on the principal display panel. The manufacturer must supply the exact name.",
        "Confirm the legal product name and place it on the front panel.",
    )


_INGREDIENT_SKIP = {
    "ingredient",
    "ingredients",
    "based",
    "list",
    "the",
    "and",
    "with",
    "contains",
    "made",
    "from",
    "this",
    "that",
    "are",
    "for",
    "claims",
    "claim",
    "product",
    "information",
    "only",
}
_INGREDIENT_STOP = re.compile(
    r"\b(?:nutritional information|nutrition information|nutrition facts|"
    r"recommended usage|directions for use|duration of us\w*|"
    r"manufactured by|marketed by|packed by|imported by|"
    r"not for medicinal|warning|caution|allergen|net quantity|net qty)\b",
    re.I,
)


def _ingredient_names(body: str) -> list[str]:
    """Names declared after an ingredient heading. The word itself is not a name."""
    body = _INGREDIENT_STOP.split(body, maxsplit=1)[0]
    body = re.sub(r"(?i)^ingredients?\b\s*[:\-]?\s*", "", body.strip())
    names: list[str] = []
    for part in re.split(r"[,;\n]|\band\b", body):
        words = [
            word
            for word in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", part)
            if word.lower() not in _INGREDIENT_SKIP
        ]
        if words:
            names.append(" ".join(words))
    return names


def _ingredient_body(label: ExtractedLabel) -> str:
    typed = label.text_for("ingredients").strip()
    if typed:
        return typed
    text = label.consumer_text
    headed = re.search(r"(?im)(?:^|\n)\s*ingredients?\b\s*[:\-]?\s*(.+)", text)
    if headed:
        return headed.group(1)
    inline = re.search(r"(?is)\bingredients?\s*:\s*(.+)", text)
    return inline.group(1) if inline else ""


def _ingredients(label: ExtractedLabel) -> CheckOutcome | None:
    if _ingredient_names(_ingredient_body(label)):
        return None
    return _missing(
        "ingredients",
        "Ingredients",
        "High",
        ["ingredients"],
        "list of ingredients declaration",
        "An ingredient list naming the ingredients was not found on the label.",
        "Add an ingredient list in descending order of composition. The manufacturer must supply the ingredients.",
        "Prepare the ingredient list from the product formulation, including additives.",
    )


def _nutrition(label: ExtractedLabel) -> CheckOutcome | None:
    region_text = label.text_for("nutrition")
    rows = [row for region in label.consumer_regions for row in region.nutrition_rows]
    if rows:
        return None
    if region_text or has_phrase(label.consumer_text, "nutritional information") or has_phrase(label.consumer_text, "nutrition information"):
        return _present_issue(
            "nutrition",
            "Nutrition information",
            "Moderate",
            ["nutrition"],
            "nutritional information table serving energy protein fat carbohydrate",
            region_text or "A nutrition heading was found.",
            "Nutrition information was found, but the nutrient rows could not be read as a table.",
            "Present nutritional information as a table with the nutrient, quantity, unit, and percent RDA where required. The manufacturer must supply the values.",
            "Rebuild the nutrition table from the laboratory or formulation record and check that each row stayed intact.",
        )
    return _missing(
        "nutrition",
        "Nutrition information",
        "Moderate",
        ["nutrition"],
        "mandatory nutritional information declaration",
        "Nutritional information was not found on the label.",
        "Add the nutritional information required for this food, with quantities and units. The manufacturer must supply the values.",
        "Confirm whether this product must carry a nutrition table and add it from the analytical record.",
    )


def _rda(label: ExtractedLabel) -> CheckOutcome | None:
    rows = [row for region in label.consumer_regions for row in region.nutrition_rows]
    if not rows or any(str(row.get("rda") or "").strip() for row in rows):
        return None
    return _present_issue(
        "nutrition_rda",
        "Nutrition information",
        "Moderate",
        ["nutrition"],
        "percent RDA nutritional information",
        label.text_for("nutrition") or "Nutrition rows were read without percent RDA.",
        "Nutrition rows were read, but no percent RDA value was found.",
        "Add the percent contribution to RDA for the nutrients that require it. The manufacturer must supply the percentages.",
        "Calculate percent RDA from the declared quantity and the applicable RDA value.",
    )


def _veg_mark(label: ExtractedLabel, text: str) -> CheckOutcome | None:
    symbols, words = _diet_marks(label, text)
    found = symbols | words
    if not found:
        return _missing(
            "veg_mark",
            "Vegetarian or non-vegetarian mark",
            "High",
            ["veg_mark"],
            "declaration regarding veg or non-veg symbol",
            "No vegetarian or non-vegetarian mark was found.",
            "Add the applicable green vegetarian symbol or brown non-vegetarian symbol.",
            "Confirm whether the symbol is printed. A green square with a green dot is vegetarian. A brown square with a brown dot is non-vegetarian.",
        )
    _ = _diet_statement(symbols, words)
    return None


def _diet_marks(label: ExtractedLabel, text: str) -> tuple[set[str], set[str]]:
    """Symbols come from the veg-mark region. Printed words are read separately. 'Veg. capsules' is not the mark."""
    symbols: set[str] = set()
    body = text
    for region in label.consumer_regions:
        if region.content_type != "veg_mark":
            continue
        lowered = region.text.lower()
        if "non-vegetarian" in lowered:
            symbols.add("non-vegetarian")
        elif "vegetarian" in lowered:
            symbols.add("vegetarian")
        body = body.replace(region.text, " ")
    words: set[str] = set()
    if re.search(r"\bnon[-\s]?vegetarian\b", body, re.I):
        words.add("non-vegetarian")
    elif re.search(r"\bvegetarian\b", body, re.I):
        words.add("vegetarian")
    return symbols, words


def _diet_statement(symbols: set[str], words: set[str]) -> str:
    parts = []
    if "vegetarian" in symbols:
        parts.append("Vegetarian mark detected: green square-and-dot symbol.")
    if "non-vegetarian" in symbols:
        parts.append("Non-vegetarian mark detected: brown square-and-dot symbol.")
    if "vegetarian" in words and "vegetarian" not in symbols:
        parts.append("Vegetarian mark detected: the word vegetarian is printed.")
    if "non-vegetarian" in words and "non-vegetarian" not in symbols:
        parts.append("Non-vegetarian mark detected: the word non-vegetarian is printed.")
    return " ".join(parts)


def detect_diet_marks(pdf_path) -> list[str]:
    """Read the green or brown square-and-dot symbol from the PDF drawings."""
    import pymupdf

    document = pymupdf.open(pdf_path)
    found: set[str] = set()
    try:
        for page in document:
            found.update(diet_marks_from_drawings(page.get_drawings()))
    finally:
        document.close()
    return [name for name in ("vegetarian", "non-vegetarian") if name in found]


def diet_marks_from_drawings(drawings) -> set[str]:
    boxes = []
    for drawing in drawings:
        rect = drawing.get("rect")
        kind = _diet_swatch(drawing.get("fill"))
        if rect is None or kind is None:
            continue
        width, height = float(rect.width), float(rect.height)
        if width < 4 or height < 4 or width > 40 or height > 40:
            continue
        if abs(width - height) > max(width, height) * 0.28:
            continue
        boxes.append((kind, width, float(rect.x0), float(rect.y0), float(rect.x1), float(rect.y1)))
    found: set[str] = set()
    for outer in boxes:
        for inner in boxes:
            if outer is inner or outer[0] != inner[0]:
                continue
            if not (0.35 * outer[1] <= inner[1] <= 0.65 * outer[1]):
                continue
            center_x = (inner[2] + inner[4]) / 2
            center_y = (inner[3] + inner[5]) / 2
            if outer[2] + 0.5 < center_x < outer[4] - 0.5 and outer[3] + 0.5 < center_y < outer[5] - 0.5:
                found.add("vegetarian" if outer[0] == "green" else "non-vegetarian")
    return found


def _diet_swatch(fill) -> str | None:
    if not fill or len(fill) < 3:
        return None
    red, green, blue = float(fill[0]), float(fill[1]), float(fill[2])
    if green >= 0.45 and green > red + 0.15 and green + 0.05 >= blue:
        return "green"
    if 0.35 <= red <= 0.75 and 0.08 <= green <= 0.45 and blue < 0.28 and red > green > blue:
        return "brown"
    return None


_CLAIM_REGION_SKIP = {
    "ingredients",
    "nutrition",
    "manufacturer",
    "licence",
    "usage",
    "batch",
    "dates",
    "mrp",
    "consumer_care",
    "net_quantity",
    "veg_mark",
    "artwork",
}
_NOT_A_CLAIM = re.compile(
    r"\b(?:not\s+(?:intended|for medicinal|to be used|a substitute)|"
    r"not\s+for\s+medicinal|keep\s+in\s+a\s+cool|out\s+of\s+reach|"
    r"protect(?:s|ed)?\s+from\s+(?:sunlight|heat|moisture)|"
    r"consult\s+(?:your\s+)?(?:doctor|physician|healthcare)|"
    r"ingredient[-\s]?based|manufactured\s+by|marketed\s+by|"
    r"recommended\s+usage|duration\s+of\s+us|"
    r"this\s+contains\s+(?:sucralose|an\s+admixture)|"
    r"phenylketonuric|not\s+recommended\s+for\s+children)\b",
    re.I,
)
_KNOWN_BANNED_CLAIM = re.compile(
    r"100\s*%\s*daily\s+requirement|stronger\s+immunity|"
    r"\b(?:high absorption(?:\s+formula)?|easily absorbed|better absorbed|faster absorption)\b|"
    r"\bhealthy\s+(?:skin|joints?|bones?|hair|nails?|eyes?|heart|teeth|gums)\b|"
    r"\b(?:cures?|prevents?|treats?|diagnos(?:e|is|tic)|mitigates?)\b.{0,50}\b"
    r"(?:disease|cancer|diabetes|covid|infection|illness|disorder)\b",
    re.I,
)
_HEALTH_CUE = re.compile(
    r"\b(?:supports?|helps?|promotes?|boosts?|improves?|enhances?|strengthens?|"
    r"protects?|reduces?|relieves?|restores?|maintains?|fights?|"
    r"clinically\s+proven|scientifically\s+proven|clinically\s+tested|"
    r"immunity|antioxidants?|detox|weight\s+loss|anti[-\s]?aging)\b",
    re.I,
)
_NUTRIENT_WORD = (
    r"protein|fibre|fiber|vitamins?(?:\s+[a-z0-9]+)?|minerals?|iron|calcium|zinc|"
    r"sodium|salt|fats?|sugars?|energy|carbohydrates?|potassium|magnesium|omega[-\s]?3"
)
_NUTRIENT_CUE = re.compile(
    rf"\b(?:(?:a\s+)?source\s+of|rich\s+in|high\s+in|low\s+(?:fat|sugar|sugars|sodium|salt|energy)|"
    rf"(?:fat|sugar|sodium|salt|gluten|cholesterol)[\s-]?free|"
    rf"free\s+from|no\s+added\s+(?:sugar|sugars|salt)|contains\s+(?:{_NUTRIENT_WORD}))\b",
    re.I,
)
_KNOWN_PERMITTED_CLAIM = re.compile(
    rf"\b(?:a\s+)?source\s+of\s+(?:{_NUTRIENT_WORD})\b|"
    rf"\b(?:high|rich)\s+in\s+(?:{_NUTRIENT_WORD})\b|"
    r"\blow\s+(?:fat|sugar|sugars|sodium|salt|energy|calorie)s?\b|"
    r"\b(?:fat|sugar|sodium|salt|gluten|cholesterol)[\s-]?free\b|"
    r"\bfree\s+from\s+(?:fat|added\s+sugar|sugar|gluten|cholesterol)\b|"
    r"\bno\s+added\s+(?:sugar|sugars|salt)\b|"
    rf"\bcontains\s+(?:{_NUTRIENT_WORD})\b",
    re.I,
)


def _claim_kind(sentence: str) -> str | None:
    """known banned, known permitted, or unknown. None means the sentence is not a claim."""
    compact = re.sub(r"\s+", " ", sentence).strip(" -•")
    if len(compact) < 12 or _NOT_A_CLAIM.search(compact):
        return None
    if _KNOWN_BANNED_CLAIM.search(compact):
        return "banned"
    if _HEALTH_CUE.search(compact):
        return "unknown"
    if _NUTRIENT_CUE.search(compact):
        return None if _KNOWN_PERMITTED_CLAIM.search(compact) else "unknown"
    return None


def _unrecognized_claims(label: ExtractedLabel) -> list[CheckOutcome]:
    """A health or nutrition claim that is neither a permitted form nor a known breach."""
    parts = [
        region.text
        for region in label.consumer_regions
        if region.content_type not in _CLAIM_REGION_SKIP and region.text.strip()
    ]
    unknown: list[str] = []
    for sentence in re.split(r"[\n.!?]+", "\n".join(parts)):
        if _claim_kind(sentence) != "unknown":
            continue
        quote = re.sub(r"\s+", " ", sentence).strip(" -•")
        if quote.lower() not in {item.lower() for item in unknown}:
            unknown.append(quote)
        if len(unknown) == 4:
            break
    if not unknown:
        return []
    return [
        _problem(
            "unrecognized_claim",
            "Unrecognized claim",
            "Moderate",
            ["claims"],
            "health claim nutrition claim advertising and claims regulations",
            "; ".join(unknown),
            "This statement reads as a health or nutrition claim. It is not a permitted nutrient-content form and it is not one of the known prohibited claims, so it has to be checked before the label is approved.",
            "Remove the statement, or replace it with a permitted nutrient-content claim that the nutrition table supports.",
            "Compare the statement with the Advertising and Claims Regulations and keep the substantiation, or delete it.",
        )
    ]


def _content_problems(label: ExtractedLabel, text: str, category: str) -> list[CheckOutcome]:
    del category  # Additive bans apply to every food category.
    """Problems the presence checks never see: claims, doses, additives, and footnotes."""
    problems: list[CheckOutcome] = []
    folded = text.lower()
    rows = [row for region in label.consumer_regions for row in region.nutrition_rows]
    if re.search(r"100\s*%\s*daily\s+requirement", folded):
        problems.append(
            _problem(
                "daily_requirement_claim",
                "“100% Daily Requirement”",
                "High",
                ["claims", "nutrition"],
                "100% daily requirement nutrition claim",
                "100% Daily Requirement",
                "This wording can mean the product supplies 100% of daily requirements generally. The panel also has nutrients with no established RDA.",
                "Delete the blanket claim, or replace it with a nutrient-specific statement such as the declared vitamin C amount and percent RDA.",
                "Recalculate each nutrient against the applicable RDA and remove any claim the panel does not support.",
            )
        )
    if re.search(r"stronger immunity", folded):
        problems.append(
            _problem(
                "immunity_claim",
                "“Supports stronger immunity”",
                "High",
                ["claims"],
                "immunity claim substantiation",
                "Supports stronger immunity",
                "“Stronger” is a comparative claim. The label does not state the comparator or the evidence.",
                "Remove “stronger”, or replace it with a permitted nutrient-function claim that identifies the nutrient and is substantiated.",
                "Keep the claim evidence, or remove the claim from the artwork.",
            )
        )
    absorption = _matched_phrases(
        text,
        r"\b(?:high absorption(?:\s+formula)?|easily absorbed|better absorbed|faster absorption)\b",
    )
    if absorption:
        problems.append(
            _problem(
                "absorption_claim",
                "Absorption claim",
                "High",
                ["claims"],
                "absorption comparative performance claim",
                "; ".join(absorption),
                "This is a performance claim. The label does not identify a comparator, method, or evidence.",
                "Remove the claim, or limit it to wording that the substantiation dossier actually supports.",
                "Obtain comparative absorption evidence, or delete the claim.",
            )
        )
    health = _matched_phrases(
        text,
        r"\bhealthy\s+(?:skin|joints?|bones?|hair|nails?|eyes?|heart|teeth|gums)\b",
    )
    if health:
        problems.append(
            _problem(
                "health_claim",
                "Health claim",
                "Moderate",
                ["claims"],
                "healthy body structure nutrient function claim",
                "; ".join(health),
                "The phrase can be read as a general health promise rather than a nutrient-function claim tied to a declared amount.",
                "Tie the wording to a specific nutrient and its quantity per serving, or remove it.",
                "Check the claim against the Advertising and Claims Regulations and the declared nutrient amounts.",
            )
        )
    if "liposomal" in folded and not re.search(r"\b(?:lecithin|phospholipids?|liposomes?)\b", folded):
        problems.append(
            _problem(
                "liposomal_composition",
                "Liposomal composition",
                "High",
                ["claims", "ingredients"],
                "liposomal vitamin C composition",
                "Liposomal",
                "The label uses “liposomal” but does not name the delivery-system composition.",
                "Name the composition, or do not use “liposomal”.",
                "Keep the quantitative formula and liposome characterisation with the artwork.",
            )
        )
    quercetin = _schedule_excess(text, rows, "quercetin", QUERCETIN_MAX_MG_PER_DAY)
    if quercetin is not None:
        problems.append(quercetin)
    discretion = _schedule_discretion(text, rows)
    if discretion is not None:
        problems.append(discretion)
    problems.extend(_prohibited_additive_findings(text))
    problems.extend(_unrecognized_claims(label))
    problems.extend(_sweetener_findings(text))
    vitamin_e = _vitamin_e_form(text, rows)
    if vitamin_e is not None:
        problems.append(vitamin_e)
    elemental = _elemental_problem(text, rows)
    if elemental:
        problems.append(elemental)
    footnote = _rda_footnote_text(label)
    if _unassigned_rda_bases(footnote):
        problems.append(
            _problem(
                "rda_footnote",
                "RDA footnote basis",
                "Low",
                ["nutrition"],
                "per serve percentage contribution to Recommended Dietary Allowance calculated on the basis",
                _quote(footnote or text, 500),
                "The nutrition footnote cites more than one basis for percent RDA, so it is unclear which reference applies to which nutrient.",
                _rda_basis_suggestion(footnote),
                "Keep each marker in the panel tied to the basis printed for it in the footnote.",
            )
        )
    if re.search(r"\bnuts\b", folded) and not re.search(
        r"\b(almond|cashew|walnut|peanut|hazelnut|pistachio|pecan|macadamia)\b", folded
    ):
        problems.append(
            _problem(
                "vague_nut_allergen",
                "Allergen declaration",
                "Moderate",
                ["allergen"],
                "allergen nuts specific name",
                "Nuts",
                "“Nuts” does not name the nut. An allergen declaration has to name the specific nut where that is the risk.",
                "Name the specific nut, or limit the statement to a documented cross-contact risk.",
                "Match the wording to the raw-material allergen declarations.",
            )
        )
    return problems


def _problem(
    check_id: str,
    element: str,
    risk: str,
    topics: list[str],
    query: str,
    evidence: str,
    deficiency: str,
    suggestion: str,
    action: str,
) -> CheckOutcome:
    return _present_issue(
        check_id,
        element,
        risk,
        topics,
        query,
        evidence,
        deficiency,
        suggestion,
        action,
        status="deficiency",
    )


# Schedule VI maximum for quercetin content. Used for any label that declares it.
QUERCETIN_MAX_MG_PER_DAY = 100.0

# Schedule I permitted chemical sources. A named form is a problem only when it is not in this list.
PERMITTED_MINERAL_FORMS = {
    "zinc": (
        "zinc sulphate",
        "zinc sulfate",
        "zinc chloride",
        "zinc citrate",
        "zinc gluconate",
        "zinc lactate",
        "zinc oxide",
        "zinc carbonate",
    ),
    "selenium": (
        "sodium selenate",
        "sodium selenite",
        "sodium hydrogen selenite",
        "selenomethionine",
        "selenious acid",
    ),
}


# Additives and colours FSSAI does not permit in food. The key is the INS code
# as printed (letter suffix included). Names cover colours that are not given a code.
# Permitted supplement additives (171, 322, 330, 421, 464, 470, 551, 955, 1201) are absent.
BANNED_ADDITIVES: dict[str, str] = {
    "128": "Red 2G",
    "443": "brominated vegetable oil",
    "924": "potassium bromate",
    "924a": "potassium bromate",
    "925": "chlorine",
    "926": "chlorine dioxide",
    "927": "azodicarbonamide",
    "927a": "azodicarbonamide",
}
BANNED_ADDITIVE_NAMES: tuple[tuple[str, str], ...] = (
    (r"\bpotassium bromate\b", "potassium bromate"),
    (r"\bazodicarbonamide\b", "azodicarbonamide"),
    (r"\bbrominated vegetable oil\b", "brominated vegetable oil"),
    (r"\brhodamine\s*b\b", "Rhodamine B"),
    (r"\bmetanil yellow\b", "Metanil yellow"),
    (r"\borange\s*(?:ii|2)\b", "Orange II"),
    (r"\bauramine\b", "Auramine"),
    (r"\bmalachite green\b", "Malachite green"),
    (r"\bsudan\s*(?:i|ii|iii|iv|1|2|3|4)\b", "Sudan dye"),
)


def _ins_numbers(text: str) -> list[str]:
    """Read each full INS code, including a letter suffix and '& 553(iii)'."""
    found: list[str] = []

    def add(number: str, letter: str, suffix: str) -> None:
        token = f"INS {number}{letter}" + (f"({suffix})" if suffix else "")
        if token.upper() not in {item.upper() for item in found}:
            found.append(token)

    pattern = re.compile(
        r"\bINS\s*(\d{3,4})([a-z])?(?:\s*\(([ivxlcdm]+)\))?"
        r"((?:\s*(?:&|,)\s*(?:INS\s*)?\d{3,4}[a-z]?(?:\s*\([ivxlcdm]+\))?)+)?",
        re.I,
    )
    for match in pattern.finditer(text):
        add(match.group(1), (match.group(2) or "").lower(), (match.group(3) or "").lower())
        for number, letter, suffix in re.findall(
            r"(\d{3,4})([a-z])?(?:\s*\(([ivxlcdm]+)\))?",
            match.group(4) or "",
            re.I,
        ):
            add(number, letter.lower(), suffix.lower())
    return found


def _ins_key(token: str) -> str:
    match = re.search(r"(\d{3,4})([a-z])?", token, re.I)
    suffix = re.search(r"\(([ivxlcdm]+)\)", token, re.I)
    number = match.group(1) if match else token
    letter = (match.group(2) or "").lower() if match else ""
    roman = f"({suffix.group(1).lower()})" if suffix else ""
    return f"{number}{letter}{roman}"


def _prohibited_additive_findings(text: str) -> list[CheckOutcome]:
    blocked: list[str] = []
    for code in _ins_numbers(text):
        name = BANNED_ADDITIVES.get(_ins_key(code))
        if name and name not in blocked:
            blocked.append(name)
    for pattern, name in BANNED_ADDITIVE_NAMES:
        if name not in blocked and re.search(pattern, text, re.I):
            blocked.append(name)
    if not blocked:
        return []
    return [
        _problem(
            "additive_permission",
            "Additive permissions",
            "High",
            ["ingredients", "health_supplement"],
            "food additive not permitted banned colour potassium bromate",
            ", ".join(blocked),
            "The label declares an additive or colour that FSSAI does not permit in food.",
            "Remove the additive or colour. Do not replace it with another non-permitted substance.",
            "Check the code and the colour name against the current food-additive regulations.",
        )
    ]


def _sweetener_findings(text: str) -> list[CheckOutcome]:
    """Flag a missing statutory sweetener declaration. A printed code alone is not a breach."""
    folded = text.lower()
    findings: list[CheckOutcome] = []
    named = {
        "950": bool(re.search(r"\bins\s*950\b|acesulfame", folded)),
        "aspartame": "aspartame" in folded,
        "saccharin": bool(re.search(r"\bsaccharin", folded)),
        "955": bool(re.search(r"\bins\s*955\b|sucralose", folded)),
    }
    sweetener_count = sum(1 for present in named.values() if present)
    if named["950"] and not re.search(r"not recommended for children", folded):
        findings.append(
            _sweetener_problem(
                "sweetener_acesulfame",
                "Acesulfame potassium is declared, and the label does not say it is not recommended for children, or for pregnant or lactating women.",
                "Add the acesulfame warning: not recommended for children, or for pregnant or lactating women.",
            )
        )
    if named["aspartame"] and "phenylketonuric" not in folded:
        findings.append(
            _sweetener_problem(
                "sweetener_aspartame",
                "Aspartame is declared, and the phenylketonuric warning was not read.",
                "Add the aspartame warning for phenylketonurics.",
            )
        )
    if named["saccharin"] and not re.search(r"not recommended for children", folded):
        findings.append(
            _sweetener_problem(
                "sweetener_saccharin",
                "Saccharin is declared, and the label does not say it is not recommended for children.",
                "Add the saccharin warning.",
            )
        )
    if sweetener_count >= 2 and "admixture" not in folded:
        findings.append(
            _sweetener_problem(
                "sweetener_admixture",
                "More than one sweetener is declared, and the admixture statement was not read.",
                "Add the statement that the food contains an admixture of the named sweeteners.",
            )
        )
    if named["955"] and "sucralose" not in folded:
        findings.append(
            _sweetener_problem(
                "sweetener_name",
                "Sucralose is identified only by INS 955. The sweetener declaration has to name sucralose.",
                "Add “This contains sucralose” in addition to the ingredient list.",
            )
        )
    return findings


def _sweetener_problem(check_id: str, deficiency: str, suggestion: str) -> CheckOutcome:
    return _problem(
        check_id,
        "Sweetener declaration",
        "Moderate",
        ["warning"],
        "sweetener declaration labelling warning acesulfame sucralose",
        deficiency,
        deficiency,
        suggestion,
        "Print the sweetener declaration required by the labelling regulations.",
    )


def _schedule_discretion(text: str, rows: list[dict]) -> CheckOutcome | None:
    if not re.search(r"healthcare professional|health care professional", text, re.I):
        return None
    if not re.search(r"or as suggested|as advised|as directed", text, re.I):
        return None
    amount = _nutrient_mg(rows, "quercetin")
    servings = _servings_per_day(text)
    if amount is None or servings is None:
        return None
    daily = amount * servings
    if daily < QUERCETIN_MAX_MG_PER_DAY:
        return None
    return _problem(
        "schedule_discretion",
        "Directions above the schedule maximum",
        "High",
        ["ingredients", "health_supplement", "usage"],
        "quercetin schedule maximum healthcare professional daily level",
        f"Quercetin {daily:g} mg per day, or as suggested by a healthcare professional",
        f"The stated amount is already {daily:g} mg per day, which is the schedule maximum for quercetin. Allowing a healthcare professional to suggest more can take the daily amount above that maximum.",
        "Limit the directions to the schedule maximum. Do not invite a higher daily amount.",
        "Align the usage line with the schedule maximum before release.",
    )


def _vitamin_e_form(text: str, rows: list[dict]) -> CheckOutcome | None:
    if not re.search(r"tocopheryl acetate|tocopherol acetate", text, re.I):
        return None
    if re.search(r"alpha[-\s]?te|tocopherol equivalent", text, re.I):
        return None
    row = next((item for item in rows if "vitamin e" in str(item.get("nutrient") or "").lower()), None)
    if row is None:
        return None
    return _problem(
        "vitamin_e_form",
        "Vitamin E form and percent RDA",
        "Moderate",
        ["nutrition", "health_supplement"],
        "vitamin E tocopheryl acetate alpha tocopherol equivalent RDA",
        f"Vitamin E {row.get('amount') or ''} {row.get('unit') or ''}".strip(),
        "The ingredient is tocopheryl acetate, and the panel states that weight as the vitamin E amount. Acetate weight is not the same as alpha-tocopherol equivalents, and the panel does not show the conversion.",
        "Declare vitamin E as alpha-tocopherol equivalents and recalculate the percent RDA from that figure.",
        "Show the conversion from the acetate to alpha-tocopherol equivalents.",
    )


def _schedule_excess(text: str, rows: list[dict], nutrient: str, maximum_mg: float) -> CheckOutcome | None:
    """Flag a declared daily amount only when it is above the schedule maximum."""
    amount = _nutrient_mg(rows, nutrient)
    servings = _servings_per_day(text)
    if amount is None or servings is None:
        return None
    daily = amount * servings
    if daily <= maximum_mg:
        return None
    return _problem(
        f"{nutrient}_level",
        f"{nutrient.title()} level",
        "High",
        ["ingredients", "health_supplement"],
        f"{nutrient} schedule maximum daily level health supplement",
        f"{nutrient.title()} {daily:g} mg per day",
        f"The declared amount is {daily:g} mg per day. The schedule maximum for {nutrient} is {maximum_mg:g} mg per day, so the declaration exceeds it.",
        f"Reduce the declared {nutrient} to {maximum_mg:g} mg per day or less, or remove it.",
        "Match the daily amount to the current schedule entry before release.",
    )


def _nutrient_mg(rows: list[dict], name: str) -> float | None:
    for row in rows:
        if name not in str(row.get("nutrient") or "").lower():
            continue
        unit = str(row.get("unit") or "").lower()
        try:
            amount = float(str(row.get("amount") or "").replace(",", ""))
        except ValueError:
            return None
        if unit in {"g", "gram", "grams"}:
            return amount * 1000
        if unit in {"mcg", "µg", "ug"}:
            return amount / 1000
        return amount
    return None


def _servings_per_day(text: str) -> float | None:
    words = {"one": 1, "two": 2, "three": 3, "four": 4, "a": 1, "an": 1}
    match = re.search(
        r"\b(one|two|three|four|a|an|\d+(?:\.\d+)?)\s+(?:tablet|capsule|sachet|gummy|serving)s?\s+per\s+day\b",
        text,
        re.I,
    )
    if match is None:
        return None
    token = match.group(1).lower()
    if token in words:
        return float(words[token])
    return float(token)


def _elemental_problem(text: str, rows: list[dict]) -> CheckOutcome | None:
    flagged = []
    for nutrient, form in re.findall(r"\b(zinc|selenium)\s*\(\s*as\s+([^)]+)\)", text, re.I):
        named = re.sub(r"\s+", " ", form).strip().lower()
        allowed = PERMITTED_MINERAL_FORMS.get(nutrient.lower(), ())
        if any(named == item or named.startswith(item) for item in allowed):
            continue
        row = next((item for item in rows if nutrient.lower() in str(item.get("nutrient") or "").lower()), None)
        amount = ""
        if row is not None:
            amount = f" {row.get('amount') or ''} {row.get('unit') or ''}".rstrip()
        flagged.append(f"{nutrient} (as {form.strip()}){amount}")
    if not flagged:
        return None
    return _problem(
        "mineral_form",
        "Mineral form",
        "High",
        ["nutrition", "ingredients", "health_supplement"],
        "permitted vitamin mineral chemical source schedule",
        "; ".join(flagged),
        "The ingredient list names a mineral form that is not in the permitted chemical-source list.",
        "Use a permitted source for that mineral, or remove the ingredient.",
        "Check the form against the current mineral-source schedule.",
    )


def _rda_footnote_text(label: ExtractedLabel) -> str:
    """The RDA footnote, not the nutrition table that sits above it."""
    marked = [
        " ".join(region.text.split())
        for region in label.consumer_regions
        if region.panel == "footnote" and region.text.strip()
    ]
    if marked:
        return " ".join(marked)
    text = re.sub(r"\s+", " ", label.consumer_text)
    match = re.search(
        r"((?:\*+\s*)?%?\s*RDA\s*\(Recommended Dietary Allowance\).{0,600}?Adequate Intake\.?)",
        text,
        re.I,
    )
    if match:
        return match.group(1).strip()
    parts = []
    for pattern in (
        r"[^.]{0,40}ICMR\s+\d{4}[^.]{0,140}",
        r"[^.]{0,40}Labelling (?:and|&) Display[^.]{0,80}",
    ):
        found = re.search(pattern, text, re.I)
        if found and not re.search(r"\d+(?:\.\d+)?\s*kcal", found.group(0), re.I):
            parts.append(found.group(0).strip(" ."))
    return ". ".join(parts)


def _rda_basis_suggestion(footnote: str) -> str:
    """Name the bases printed in the footnote instead of substituting one of them."""
    bases = []
    icmr = re.search(r"ICMR\s+\d{4}[^.]{0,140}", footnote or "", re.I)
    display = re.search(r"Labelling (?:and|&) Display[^.]{0,80}", footnote or "", re.I)
    if icmr:
        bases.append(re.sub(r"\s+", " ", icmr.group(0)).strip(" ,;"))
    if display:
        bases.append(re.sub(r"\s+", " ", display.group(0)).strip(" ,;"))
    if len(bases) >= 2:
        return (
            "The footnote states two bases: "
            + "; ".join(bases)
            + ". Keep each marker tied to the basis printed for it."
        )
    return "Use one stated RDA basis for each nutrient and make every marker in the panel match the footnote."


def _unassigned_rda_bases(footnote: str) -> bool:
    """Two RDA bases are a problem only when the footnote does not say which marker uses which."""
    if not footnote:
        return False
    folded = footnote.lower()
    has_icmr = "icmr" in folded
    has_display = "labelling & display" in folded or "labelling and display" in folded
    if not (has_icmr and has_display):
        return False
    icmr_marker = re.search(r"(?:\*|＊|#).{0,140}icmr|icmr.{0,140}(?:\*|＊|#)", folded)
    display_marker = re.search(r"\^.{0,180}labelling|labelling.{0,80}(?:and|&)\s*display", folded)
    return not (icmr_marker and display_marker)


def _licence(text: str) -> CheckOutcome | None:
    numbers = find_licence_numbers(text)
    if numbers:
        return None
    if re.search(r"\bfssai\b|lic\.?\s*no", text, re.I):
        return _present_issue(
            "fssai_licence",
            "FSSAI licence number",
            "High",
            ["licence"],
            "FSSAI logo and licence number",
            "An FSSAI reference was found without a 14-digit licence number.",
            "The label mentions FSSAI, but a 14-digit licence number was not read.",
            "Print the 14-digit FSSAI licence number with the FSSAI logo. The manufacturer must supply the licence number.",
            "Check the licence certificate and correct the number printed on the label.",
        )
    return _missing(
        "fssai_licence",
        "FSSAI licence number",
        "High",
        ["licence"],
        "FSSAI logo and licence number on the label",
        "The FSSAI licence number was not found on the label.",
        "Add the FSSAI logo and the 14-digit licence number. The manufacturer must supply the licence number.",
        "Take the number from the valid FSSAI licence and add it to the label.",
    )


_QUANTITY = re.compile(
    r"\d+(?:\.\d+)?\s*(?:g|kg|mg|ml|l|litre|liter|capsules?|tablets?|softgels?|sachets?|pieces?|units?)\b",
    re.I,
)
_DATE_HEADING = re.compile(
    r"\b(best before|use by|expiry|exp\.|mfg\.?|pkd\.?|date of manufacture|date of packing)\b",
    re.I,
)
_DATE_VALUE = re.compile(
    r"\b(?:\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d+\s*(?:months?|days?|years?)|[A-Za-z]{3,9}\s+\d{4})\b",
    re.I,
)


def _net_quantity(text: str) -> CheckOutcome | None:
    phrase = re.search(r"\bnet\s*(?:quantity|qty|wt\.?|weight|content)\b", text, re.I)
    if phrase:
        window = text[max(0, phrase.start() - 48) : phrase.end() + 48]
        if _QUANTITY.search(window):
            return None
    for line in text.splitlines():
        if re.match(
            r"^\d+(?:\.\d+)?\s*(?:g|kg|mg|ml|l|litre|liter|capsules?|tablets?|softgels?|sachets?|pieces?|units?)\b",
            line.strip(),
            re.I,
        ):
            return None
    if phrase:
        return _present_issue(
            "net_quantity",
            "Net quantity",
            "Moderate",
            ["net_quantity"],
            "net quantity declaration on the package",
            phrase.group(0),
            "The net-quantity heading is on the label, but no quantity was read after it.",
            "Print the net quantity with its unit. The manufacturer must supply the quantity.",
            "Confirm the packed quantity and declare it as required by the labelling and legal metrology rules.",
            status="deficiency",
        )
    return _missing(
        "net_quantity",
        "Net quantity",
        "Moderate",
        ["net_quantity"],
        "net quantity declaration on the package",
        "The net quantity was not found on the label.",
        "Add the net quantity with the correct unit. The manufacturer must supply the quantity.",
        "Confirm the packed quantity and declare it as required by the labelling and legal metrology rules.",
    )


def _batch(text: str) -> CheckOutcome | None:
    window = _after_heading(
        text,
        r"\b(?:batch|lot)\s*(?:no\.?|number|code|#|:)?",
        r"\b(?:mfg|date of manufacture|use by|best before|expiry|exp\.?|mrp|net)\b",
    )
    if window is None:
        return _missing(
            "batch",
            "Batch or lot identification",
            "Moderate",
            ["batch"],
            "lot number batch number or code number",
            "A batch or lot identification was not found on the label.",
            "Add a batch, lot, or code number. The manufacturer must supply the code used for this pack.",
            "Confirm the traceability code that will be printed on each batch.",
        )
    if re.search(r"\d", window):
        return None
    return _present_issue(
        "batch",
        "Batch or lot identification",
        "Moderate",
        ["batch"],
        "lot number batch number or code number",
        "Batch",
        "The batch or lot heading is on the label, but no code was read after it.",
        "Print the batch, lot, or code number in that field. The manufacturer must supply the code used for this pack.",
        "Confirm the traceability code that will be printed on each batch.",
        status="deficiency",
    )


def _dates(text: str) -> CheckOutcome | None:
    headings = list(_DATE_HEADING.finditer(text))
    if not headings:
        return _missing(
            "date_marking",
            "Date marking",
            "Moderate",
            ["date_marking"],
            "date of manufacture expiry best before or use by",
            "Date marking was not found on the label.",
            "Add the required date marking, such as the date of manufacture and best-before or use-by date. The manufacturer must supply the dates.",
            "Confirm which date mark applies to this food and leave a readable field on the pack.",
        )
    for heading in headings:
        window = text[heading.end() : heading.end() + 48]
        stop = _DATE_HEADING.search(window)
        if stop:
            window = window[: stop.start()]
        if not _DATE_VALUE.search(window):
            return _present_issue(
                "date_marking",
                "Date marking",
                "Moderate",
                ["date_marking"],
                "date of manufacture expiry best before or use by",
                heading.group(0),
                "A date heading is on the label, but no date was read after it.",
                "Print the date of manufacture and the best-before or use-by date. The manufacturer must supply the dates.",
                "Confirm which date mark applies to this food and leave a readable field on the pack.",
                status="deficiency",
            )
    return None


def _after_heading(text: str, pattern: str, stop: str) -> str | None:
    match = re.search(pattern, text, re.I)
    if match is None:
        return None
    window = text[match.end() : match.end() + 48]
    return re.split(stop, window, maxsplit=1, flags=re.I)[0]


def _mrp(text: str) -> CheckOutcome | None:
    if re.search(r"\b(m\.?\s*r\.?\s*p\.?|maximum retail price)\b", text, re.I):
        return None
    return _missing(
        "mrp",
        "Maximum retail price",
        "Moderate",
        ["mrp"],
        "maximum retail price inclusive of all taxes",
        "The maximum retail price was not found on the label.",
        "Add the maximum retail price, inclusive of all taxes. The manufacturer must supply the price.",
        "Confirm the retail price and the legal metrology declaration required for this package.",
    )


def _consumer_care(text: str) -> CheckOutcome | None:
    if has_phrase(text, "consumer care") or has_phrase(text, "customer care") or has_phrase(text, "for complaints"):
        return None
    if re.search(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", text, re.I):
        return None
    if re.search(r"\b(?:\+91[\s-]?)?[6-9]\d{9}\b", text):
        return None
    return _missing(
        "consumer_care",
        "Consumer care details",
        "Moderate",
        ["consumer_care"],
        "consumer care email telephone complaint",
        "Consumer-care contact details were not found on the label.",
        "Add the name, address, and email or telephone number of the person who can be contacted. The manufacturer must supply those details.",
        "Use the current customer-care contact and keep evidence that the address and number are active.",
    )


_PARTY_HEADING = re.compile(
    r"\b(manufactured by|mfd\.?\s*by|marketed by|packed by|imported by)\b",
    re.I,
)
_ADDRESS_STOP = re.compile(
    r"\b(?:manufactured by|mfd\.?\s*by|marketed by|packed by|imported by|"
    r"batch|lot\s*(?:no|number)|mfg|date of manufacture|use by|best before|"
    r"mrp|net quantity|net qty|ingredients?|lic\.?\s*no|fssai|"
    r"customer care|consumer care|for complaints|contact us)\b",
    re.I,
)
# A PIN is six digits, does not start with 0, and may be written 110020 or 110 020.
_PIN_CODE = re.compile(r"(?<!\d)([1-9]\d{2})[ \-]?(\d{3})(?!\d)")


def _address_has_pin(text: str) -> bool:
    """The PIN has to sit in a manufacturer, packer, or marketer address, not elsewhere."""
    for heading in _PARTY_HEADING.finditer(text):
        window = text[heading.end() : heading.end() + 320]
        stop = _ADDRESS_STOP.search(window)
        if stop:
            window = window[: stop.start()]
        if _PIN_CODE.search(window) and re.search(r"[A-Za-z]{3,}", window):
            return True
    return False


def _manufacturer(text: str) -> CheckOutcome | None:
    named = _PARTY_HEADING.search(text)
    if named is None and (
        has_phrase(text, "manufactured by")
        or has_phrase(text, "marketed by")
        or has_phrase(text, "packed by")
    ):
        named = re.search(r"manufactured|marketed|packed", text, re.I)
    if named and _address_has_pin(text):
        return None
    if named:
        return _present_issue(
            "manufacturer",
            "Manufacturer or marketer address",
            "Moderate",
            ["manufacturer"],
            "name and complete address of the manufacturer marketer or packer",
            named.group(0),
            "A manufacturer or marketer is named, but the address block does not contain a PIN code.",
            "Add the complete address, including the PIN code, after the manufacturer or marketer name. The manufacturer must supply the address.",
            "Match the address to the FSSAI licence and the legal entity named on the label.",
        )
    return _missing(
        "manufacturer",
        "Manufacturer or marketer name and address",
        "High",
        ["manufacturer"],
        "name and complete address of the manufacturer or marketer",
        "The manufacturer or marketer name and address were not found.",
        "Add the name and complete address of the manufacturer, packer, or marketer. The manufacturer must supply the legal name and address.",
        "Use the name and address shown on the FSSAI licence.",
    )


def _allergen(text: str) -> CheckOutcome | None:
    ingredients = ""
    match = re.search(r"\bingredients?\b[:\s].+", text, re.I | re.S)
    if match:
        ingredients = match.group(0)
    haystack = ingredients or text
    found = [name for name in ALLERGENS if re.search(rf"\b{name}\b", haystack, re.I)]
    if not found:
        return None
    if re.search(r"\ballergen", text, re.I):
        return None
    return _present_issue(
        "allergen",
        "Allergen declaration",
        "Moderate",
        ["allergen"],
        "allergen declaration contains",
        ", ".join(found),
        f"The label mentions {', '.join(found)}, but a separate allergen declaration was not found.",
        "Add an allergen declaration for the allergens present in the ingredients. The manufacturer must confirm the allergen list.",
        "Check the formulation and add the allergen statement required for this food.",
    )


def _disease_claims(text: str) -> CheckOutcome | None:
    hits = []
    flat = re.sub(r"\s+", " ", text)
    for sentence in re.split(r"[.]+", flat):
        if DISCLAIMER.search(sentence) or re.search(r"\bnot\b.{0,80}\b(intended|diagnose|cure|treat|prevent)", sentence, re.I):
            continue
        if DISEASE_CLAIM.search(sentence):
            hits.append(sentence.strip())
    if not hits:
        return None
    return _present_issue(
        "disease_claim",
        "Health or disease claim",
        "High",
        ["claims"],
        "prohibited disease risk reduction or medicinal claim advertisement",
        hits[0],
        "The label appears to claim that the food prevents, treats, or cures a disease.",
        "Remove the disease-prevention, treatment, or cure claim. Do not replace it with another medicinal claim.",
        "Review every marketing line against the advertising and claims regulations before the label is approved.",
        status="claim",
    )


def _usage(text: str) -> CheckOutcome | None:
    if re.search(r"\b(recommended usage|directions for use|dosage|how to use|serving suggestion|one tablet|one capsule)\b", text, re.I):
        return None
    return _missing(
        "recommended_usage",
        "Recommended usage",
        "Moderate",
        ["usage", "health_supplement"],
        "recommended usage health supplement",
        "Recommended usage was not found on the label.",
        "Add the recommended usage. The manufacturer must supply the serving directions.",
        "Confirm the usage direction against the product approval or formulation record.",
    )


def _medicinal_caution(text: str) -> CheckOutcome | None:
    if has_phrase(text, "not for medicinal use") or has_phrase(text, "not to be used as a medicine"):
        return None
    return _missing(
        "medicinal_caution",
        "Not-for-medicinal-use caution",
        "Moderate",
        ["health_supplement", "warning"],
        "health supplement not for medicinal use",
        "A caution that the product is not for medicinal use was not found.",
        "Add a caution that the product is not for medicinal use, using the wording required for this category.",
        "Confirm the exact caution required for a health supplement, nutraceutical, or food for special dietary use.",
    )


def _extraction_notes(label: ExtractedLabel) -> list[CheckOutcome]:
    notes: list[CheckOutcome] = []
    for index, conflict in enumerate(label.conflicts[:5], start=1):
        notes.append(
            _present_issue(
                f"extraction_conflict_{index}",
                "Label extraction",
                "Low",
                ["general"],
                "label text conflict",
                conflict,
                conflict,
                "Compare this passage with the original artwork and keep the text that is actually printed.",
                "No wording change is suggested until the two readings are reconciled.",
                status="conflict",
            )
        )
    if label.warnings:
        notes.append(
            _present_issue(
                "extraction_warning",
                "Label extraction",
                "Low",
                ["general"],
                "unreadable label text",
                " ".join(label.warnings[:4]),
                " ".join(label.warnings[:4]),
                "Check the unclear passage against the original label before relying on it.",
                "Re-read the page image. Do not treat uncertain text as a confirmed declaration.",
                status="uncertain",
            )
        )
    return notes
