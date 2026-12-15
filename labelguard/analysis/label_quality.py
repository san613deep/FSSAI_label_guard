"""Label-text checks driven by the local schedule store. No brand names."""

from __future__ import annotations

import re

from labelguard.analysis.checks import CheckOutcome, _problem
from labelguard.knowledge.store import load_store
from labelguard.schemas import ExtractedLabel

_INDEX: dict | None = None

_QUALIFYING = (
    "vitamin",
    "ascorbic",
    "tocopher",
    "zinc",
    "selenium",
    "calcium",
    "iron",
    "folic",
    "folate",
    "biotin",
    "niacin",
    "thiamin",
    "riboflavin",
    "cobalamin",
    "retinol",
    "magnesium",
    "potassium",
    "iodine",
    "copper",
    "manganese",
    "taurine",
    "lysine",
    "leucine",
    "methionine",
    "carnitine",
    "choline",
)

_STANDARD_ROW = re.compile(
    r"energy|protein|carb|sugar|fat|sodium|fibre|fiber|cholesterol|vitamin|"
    r"calcium|iron|zinc|selenium|magnesium|potassium|iodine|copper|manganese|moisture",
    re.I,
)

_NAMED_ADDITIVES = {
    "magnesium stearate": "470",
    "silicon dioxide": "551",
    "microcrystalline cellulose": "460",
    "titanium dioxide": "171",
    "hydroxypropyl methyl cellulose": "464",
    "sodium benzoate": "211",
    "citric acid": "330",
    "sucralose": "955",
    "acesulfame": "950",
}


def label_quality(label: ExtractedLabel, text: str) -> list[CheckOutcome]:
    findings: list[CheckOutcome] = []
    findings.extend(_classification(text, label))
    findings.extend(_botanical_authority(text))
    findings.extend(_named_additive_ins(text))
    duration = _vague_duration(label)
    if duration is not None:
        findings.append(duration)
    grammar = _mandatory_grammar(text)
    if grammar is not None:
        findings.append(grammar)
    findings.extend(_blank_prices(text))
    placed = _misplaced_nutrition(label)
    if placed is not None:
        findings.append(placed)
    return findings


def _index() -> dict:
    global _INDEX
    if _INDEX is not None:
        return _INDEX
    botanicals: dict[str, bool] = {}
    binomial = re.compile(r"\b([A-Z][a-z]{3,})\s+([a-z]{4,})")
    for provision in load_store():
        ref = provision.provision_ref
        if "Schedule – IV" not in ref and "Schedule IV" not in ref:
            continue
        if "Health Supplement" not in provision.regulation_name and "Nutraceutical" not in provision.regulation_name:
            continue
        match = binomial.search(ref)
        if match is None:
            continue
        name = f"{match.group(1)} {match.group(2)}".lower()
        author = re.match(r"\s+\(?([A-Za-z]{1,6})\.?", ref[match.end() : match.end() + 12])
        token = author.group(1) if author else ""
        botanicals[name] = token or botanicals.get(name, "")
    _INDEX = {"botanicals": botanicals}
    return _INDEX


def _classification(text: str, label: ExtractedLabel) -> list[CheckOutcome]:
    if not re.search(r"health\s+supplement", text, re.I):
        return []
    matched = _matched_botanicals(text)
    if not matched:
        return []
    if _has_qualifying_nutrient(text, label):
        return []
    names = ", ".join(name.title() for name in matched)
    return [
        _problem(
            "supplement_classification",
            "Health supplement classification",
            "High",
            ["health_supplement", "ingredients"],
            "health supplement schedule I schedule II schedule IV botanical",
            names,
            "The label says health supplement, but the declared substance is a Schedule IV botanical and no Schedule I or Schedule II nutrient was declared.",
            "Add a Schedule I or Schedule II nutrient, or change the category declaration to one the formulation actually supports.",
            "Match the licence category, the formulation, and the schedule entry before printing.",
        )
    ]


_PLANT_PARTS = {
    "bark",
    "extract",
    "flower",
    "fruit",
    "gum",
    "leaf",
    "oil",
    "powder",
    "resin",
    "rhizome",
    "root",
    "seed",
    "standardized",
}


def _botanical_authority(text: str) -> list[CheckOutcome]:
    """The schedule author (L., Roxb.) is a citation, not required label text.

    A printed binomial is enough. A finding is raised only when the label prints
    an author abbreviation that disagrees with the schedule entry.
    """
    conflicts = []
    authors = _index()["botanicals"]
    for name in _matched_botanicals(text):
        expected = str(authors.get(name) or "")
        if not expected:
            continue
        for match in re.finditer(re.escape(name), text, re.I):
            tail = text[match.end() : match.end() + 16]
            printed = re.match(r"\s+([A-Za-z]{1,6})\.?\b", tail)
            if printed is None or printed.group(1).lower() in _PLANT_PARTS:
                continue
            if printed.group(1).lower().rstrip(".") != expected.lower().rstrip("."):
                conflicts.append(name.title())
                break
    if not conflicts:
        return []
    return [
        _problem(
            "botanical_name",
            "Botanical name",
            "Moderate",
            ["ingredients", "health_supplement"],
            "botanical name schedule IV scientific name",
            ", ".join(conflicts),
            "The author abbreviation printed after the scientific name does not match the schedule entry.",
            "Print the scientific name used in the schedule. The author abbreviation is optional.",
            "Check the name against the schedule entry and the raw-material specification.",
        )
    ]


def _named_additive_ins(text: str) -> list[CheckOutcome]:
    missing = []
    for name, number in _NAMED_ADDITIVES.items():
        for match in re.finditer(re.escape(name), text, re.I):
            window = text[match.start() : match.end() + 24]
            if re.search(rf"\bINS\s*{number}\b", window, re.I):
                continue
            missing.append(name)
            break
    if not missing:
        return []
    return [
        _problem(
            "additive_ins_number",
            "Additive INS number",
            "Moderate",
            ["ingredients"],
            "additive functional class specific name INS number",
            ", ".join(missing),
            "An additive is named without its INS number beside the name.",
            "Print the functional class, the specific name, and the INS number together.",
            "Confirm the INS number for that additive and the permitted use in this format.",
        )
    ]


_DURATION_SENTENCE = re.compile(
    r"duration of us\w*[^.]{0,140}(?:physiological|medical condition|depends upon)",
    re.I,
)


def _vague_duration(label: ExtractedLabel) -> CheckOutcome | None:
    """Duration belongs in the usage instructions.

    The physiological-condition sentence is the duration declaration when it is
    printed with the usage text. It is a finding only when that sentence was
    read inside the nutrition table.
    """
    usage = "\n".join(
        region.text
        for region in label.consumer_regions
        if region.content_type != "nutrition" and region.text.strip()
    )
    if _DURATION_SENTENCE.search(usage):
        return None
    nutrition = "\n".join(
        region.text
        for region in label.consumer_regions
        if region.content_type == "nutrition" and region.text.strip()
    )
    if not _DURATION_SENTENCE.search(nutrition):
        return None
    return _problem(
        "vague_duration",
        "Duration of use",
        "Moderate",
        ["usage", "health_supplement"],
        "duration of usage health supplement",
        "Duration of use",
        "The duration statement was found in the nutrition table. Duration of use belongs with the usage instructions.",
        "Move the duration statement to the usage instructions.",
        "Keep the duration with the recommended usage, not in the nutrition table.",
    )


def _mandatory_grammar(text: str) -> CheckOutcome | None:
    match = re.search(r".{0,40}\bnot be used\b.{0,40}", text, re.I)
    if match is None:
        return None
    return _problem(
        "mandatory_grammar",
        "Mandatory statement wording",
        "Low",
        ["health_supplement", "warning"],
        "health supplement substitute for a varied diet",
        re.sub(r"\s+", " ", match.group(0)).strip(),
        "A mandatory sentence uses “not be used” where the prescribed wording is “not to be used”.",
        "Change “not be used” to “not to be used”.",
        "Match the sentence to the prescribed health-supplement warning.",
    )


_DEFERRED_PRICE = re.compile(
    r"(?:check|see|refer to|printed on|mentioned on|as printed on|bottom of).{0,40}"
    r"(?:bottle|container|pack|jar|carton)",
    re.I,
)


def _price_is_blank(text: str, pattern: str) -> bool:
    match = re.search(pattern, text, re.I)
    if match is None:
        return False
    if pattern.startswith(r"\busp") and re.match(r"\s*(?:©|®|tm\b)", text[match.end() :], re.I):
        return False
    window = text[match.end() : match.end() + 80]
    if re.search(r"(?:₹|rs\.?|inr|`)\s*\d|\d", window[:24], re.I):
        return False
    context = text[max(0, match.start() - 40) : match.end() + 140]
    return _DEFERRED_PRICE.search(context) is None


def _blank_prices(text: str) -> list[CheckOutcome]:
    blanks = []
    if _price_is_blank(text, r"\bmrp\b"):
        blanks.append("MRP")
    if _price_is_blank(text, r"\busp\b|unit sale price"):
        blanks.append("unit sale price")
    if not blanks:
        return []
    return [
        _problem(
            "blank_price",
            "Price declaration",
            "Moderate",
            ["mrp"],
            "maximum retail price unit sale price inclusive of taxes",
            ", ".join(blanks),
            "The price field is on the label, but no amount was read in it.",
            "Print the maximum retail price inclusive of all taxes, and the unit sale price where that declaration applies.",
            "Fill the price from the current packaged-commodity declaration before printing.",
        )
    ]


def _misplaced_nutrition(label: ExtractedLabel) -> CheckOutcome | None:
    """Rows inside the nutrition table are the composition. They are not a separate extract.

    A finding is raised only when an extract amount is stated in a claims region
    and that extract is not already a row of the nutrition table.
    """
    row_names = [
        str(row.get("nutrient") or "").strip()
        for region in label.consumer_regions
        if region.content_type == "nutrition"
        for row in region.nutrition_rows
    ]
    if not any(_STANDARD_ROW.search(name) for name in row_names):
        return None
    folded_rows = [name.lower() for name in row_names if len(name) > 3]
    misplaced: list[str] = []
    for region in label.consumer_regions:
        if region.content_type != "claims":
            continue
        for line in re.split(r"[\n.]", region.text):
            cleaned = re.sub(r"\s+", " ", line).strip()
            if len(cleaned) < 8 or not re.search(r"\d", cleaned):
                continue
            folded = cleaned.lower()
            if any(name in folded for name in folded_rows):
                continue
            if re.search(r"\b(?:extract|peptide|herb|botanical)\b", cleaned, re.I) or _matched_botanicals(cleaned):
                if cleaned not in misplaced:
                    misplaced.append(cleaned)
    if not misplaced:
        return None
    return _problem(
        "nutrition_placement",
        "Nutrition table placement",
        "Moderate",
        ["nutrition", "health_supplement"],
        "nutritionally physiologically relevant substance nutrition information",
        "; ".join(misplaced),
        "An extract amount is stated outside the nutrition table and the ingredient list.",
        "Declare that amount in the nutrition table or the ingredient list, not as a separate claim.",
        "Keep composition amounts in the nutrition table and verify them against the formula.",
    )


def _matched_botanicals(text: str) -> list[str]:
    folded = text.lower()
    return [name for name in _index()["botanicals"] if re.search(rf"\b{re.escape(name)}\b", folded)]


def _has_qualifying_nutrient(text: str, label: ExtractedLabel) -> bool:
    row_names = " ".join(
        str(row.get("nutrient") or "")
        for region in label.consumer_regions
        for row in region.nutrition_rows
    ).lower()
    if any(token in row_names for token in _QUALIFYING):
        return True
    return bool(re.search(r"\b(vitamin|ascorbic|tocopheryl|zinc|selenium|folic acid|taurine)\b", text, re.I))
