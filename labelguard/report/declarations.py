"""Verification sections for every label. Low unless a real defect is found."""

from __future__ import annotations

import re
from dataclasses import dataclass

from labelguard.schemas import ExtractedLabel

RETAIN = "Retain only if the calculation is correct for the applicable regulatory reference."
VERIFY = "Verify it against the label artwork and the brand's record."
SCIENTIFIC = (
    "These details were written by the brand. "
    "Verify them by a scientific method, including how the brand verified them."
)

_QUANTITY = re.compile(r"\d+(?:\.\d+)?\s*(?:mg|g|mcg|µg|μg|kcal|%)\b", re.I)
_SERVING = re.compile(
    r"serving size\s*[:.]?\s*"
    r"(\d+(?:\.\d+)?\s*(?:tablets?|capsules?|softgels?|sachets?|pieces?|g|ml|l|kg)"
    r"(?:\s*\([^)\n]{0,40}\))?)",
    re.I,
)
_USAGE = re.compile(
    r"recommended usage(?:\s+level)?\s*[:.]?\s*"
    r"((?:one|two|\d+)\s+(?:tablets?|capsules?|softgels?|sachets?)[^.\n]{0,80})",
    re.I,
)
_USAGE_LOOSE = re.compile(
    r"\b((?:one|two|\d+)\s+(?:tablets?|capsules?|softgels?)\s+(?:per|twice|once|a|daily)[^.\n]{0,60})",
    re.I,
)
_EMAIL = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(
    r"(?<!\d)(?:1800[\s-]?\d{6,8}|\+91[\s-]?[6-9]\d{9}|[6-9]\d{9})(?!\d)"
)
_DISCLAIMER = re.compile(
    r"(?:not intended to diagnose[^.]{0,80}"
    r"|not for medicinal use[^.]{0,40}"
    r"|not (?:to be used as a|a) substitute for a varied diet[^.]{0,40}"
    r"|wastage[^.]{0,140}"
    r"|shall not guarantee[^.]{0,140}"
    r"|authenticity of the product[^.]{0,80}"
    r"|product return[^.]{0,80}"
    r"|consult (?:your |a )?doctor[^.]{0,80}"
    r"|out of reach of children[^.]{0,40}"
    r"|keep in a cool[^.]{0,60})",
    re.I,
)


@dataclass(frozen=True)
class DeclarationSection:
    check_id: str
    title: str
    risk: str
    verify_note: str
    rows: tuple[tuple[str, str, str], ...]
    defect: str = ""


def build_sections(label: ExtractedLabel | None, category: str = "") -> list[DeclarationSection]:
    text = label.consumer_text if label is not None else ""
    return [
        _scientific(),
        _ingredients(label, text),
        _nutrition(label, text),
        _address(text),
        _contact(text),
        _usage(text, category),
        _disclaimers(text),
    ]


def outcomes_for(sections: list[DeclarationSection]):
    from labelguard.analysis.checks import _present_issue

    outcomes = []
    for section in sections:
        quoted = "; ".join(
            f"{item}: {value}" for item, value, _note in section.rows if value and "Not read" not in value
        )
        if section.defect:
            outcomes.append(
                _present_issue(
                    section.check_id,
                    section.title,
                    section.risk,
                    ["general"],
                    section.title,
                    quoted or "Not read on the label.",
                    section.defect,
                    "Correct this declaration, then verify the corrected value against the record.",
                    "This section found a defect, so it is no longer only a verification note.",
                    status="deficiency",
                )
            )
            continue
        outcomes.append(
            _present_issue(
                section.check_id,
                section.title,
                "Low",
                ["general"],
                section.title,
                quoted or section.verify_note,
                section.verify_note,
                "No wording change is required unless the printed value does not match the record.",
                "Low severity is a verification note. It does not by itself fail the label.",
                status="verification",
            )
        )
    return outcomes


def _scientific() -> DeclarationSection:
    return DeclarationSection(
        check_id="verify_scientific",
        title="Scientific verification",
        risk="Low",
        verify_note=SCIENTIFIC,
        rows=(("Brand declarations", "As printed on this label.", SCIENTIFIC),),
    )


def _ingredients(label: ExtractedLabel | None, text: str) -> DeclarationSection:
    from labelguard.report.extraction_sheet import _ingredients as read_ingredients

    listed = read_ingredients(label, text) if label is not None else ""
    if not listed:
        return DeclarationSection(
            check_id="verify_ingredients",
            title="Ingredients",
            risk="High",
            verify_note=VERIFY,
            rows=(("Ingredient list", "Not read on the label.", VERIFY),),
            defect="The ingredient list was not read, so the names and any quantities cannot be verified.",
        )
    rows = [("Full ingredient list", listed, VERIFY)]
    for name in _split_ingredients(listed):
        note = RETAIN if _QUANTITY.search(name) else "Verify this name against the formulation."
        rows.append((name, name, note))
    return DeclarationSection(
        check_id="verify_ingredients",
        title="Ingredients",
        risk="Low",
        verify_note=f"{VERIFY} {RETAIN}",
        rows=tuple(rows),
    )


def _nutrition(label: ExtractedLabel | None, text: str) -> DeclarationSection:
    servings = _unique(_SERVING.findall(text))
    nutrient_rows = []
    if label is not None:
        seen = set()
        for region in label.consumer_regions:
            for item in region.nutrition_rows:
                nutrient = str(item.get("nutrient") or "").strip()
                if not nutrient or nutrient.lower() in seen:
                    continue
                seen.add(nutrient.lower())
                nutrient_rows.append(_nutrient_line(item))
    if not nutrient_rows and not servings:
        return DeclarationSection(
            check_id="verify_nutrition",
            title="Nutrition table",
            risk="Moderate",
            verify_note=VERIFY,
            rows=(("Nutrition table", "Not read on the label.", VERIFY),),
            defect="The nutrition table was not read, so the amounts, serving size, and percent RDA cannot be verified.",
        )
    if len({_norm(item) for item in servings}) > 1:
        shown = " and ".join(servings)
        rows = [("Serving size", item, RETAIN) for item in servings]
        rows.extend(nutrient_rows)
        return DeclarationSection(
            check_id="verify_nutrition",
            title="Nutrition table",
            risk="Moderate",
            verify_note=VERIFY,
            rows=tuple(rows),
            defect=f"The label states more than one serving size: {shown}.",
        )
    rows = []
    for serving in servings:
        rows.append(("Serving size", serving, RETAIN))
    rows.extend(nutrient_rows)
    note = (
        "Verify the grams, the serving size, and each percent RDA once. "
        f"{RETAIN} {VERIFY} This note does not by itself fail the label."
    )
    return DeclarationSection(
        check_id="verify_nutrition",
        title="Nutrition table",
        risk="Low",
        verify_note=note,
        rows=tuple(rows),
    )


def _address(text: str) -> DeclarationSection:
    from labelguard.analysis.checks import _PARTY_HEADING, _address_has_pin
    from labelguard.report.extraction_sheet import _manufacturer_address

    manufactured = _manufacturer_address(text)
    marketed = _grab(text, r"Marketed\s+By:\s*(.+?)(?:\||\bLic\.|\bFSSAI|$)")
    rows = []
    if manufactured:
        rows.append(("Manufacturer address", manufactured, VERIFY))
    if marketed:
        rows.append(("Marketed by", marketed, VERIFY))
    if _address_has_pin(text):
        if not rows:
            rows.append(("Address", "A manufacturer or marketer address with a PIN code was read.", VERIFY))
        return DeclarationSection(
            check_id="verify_address",
            title="Manufacturer address",
            risk="Low",
            verify_note=VERIFY,
            rows=tuple(rows),
        )
    if _PARTY_HEADING.search(text):
        if not rows:
            rows.append(("Address", "A name was read without a PIN code in that address.", VERIFY))
        return DeclarationSection(
            check_id="verify_address",
            title="Manufacturer address",
            risk="Moderate",
            verify_note=VERIFY,
            rows=tuple(rows),
            defect="A manufacturer or marketer is named, but the address block does not contain a PIN code.",
        )
    return DeclarationSection(
        check_id="verify_address",
        title="Manufacturer address",
        risk="High",
        verify_note=VERIFY,
        rows=(("Address", "Not read on the label.", VERIFY),),
        defect="The manufacturer or marketer name and address were not read.",
    )


def _contact(text: str) -> DeclarationSection:
    emails = _unique(_EMAIL.findall(text))
    phones = _unique(_compact_phone(match) for match in _PHONE.findall(text))
    rows = [("Email", email, VERIFY) for email in emails]
    rows.extend(("Contact number", phone, VERIFY) for phone in phones)
    if rows:
        return DeclarationSection(
            check_id="verify_contact",
            title="Contact number",
            risk="Low",
            verify_note=VERIFY,
            rows=tuple(rows),
        )
    return DeclarationSection(
        check_id="verify_contact",
        title="Contact number",
        risk="Moderate",
        verify_note=VERIFY,
        rows=(("Contact number", "Not read on the label.", VERIFY),),
        defect="A contact number or email address was not read.",
    )


def _usage(text: str, category: str) -> DeclarationSection:
    from labelguard.analysis.checks import SUPPLEMENT_CATEGORIES

    match = _USAGE.search(text) or _USAGE_LOOSE.search(text)
    if match:
        direction = re.sub(r"\s+", " ", match.group(1)).strip(" .")
        return DeclarationSection(
            check_id="verify_usage",
            title="Recommended usage",
            risk="Low",
            verify_note=VERIFY,
            rows=(("Recommended usage", direction, VERIFY),),
        )
    required = category in SUPPLEMENT_CATEGORIES
    return DeclarationSection(
        check_id="verify_usage",
        title="Recommended usage",
        risk="Moderate" if required else "Low",
        verify_note=VERIFY,
        rows=(("Recommended usage", "Not read on the label.", VERIFY),),
        defect="Recommended usage was not read." if required else "",
    )


_HEADING_CUT = re.compile(
    r"\b(?:marketed by|manufactured by|packed by|imported by|"
    r"nutritional information|nutrition information|ingredients?|net quantity|batch no)\b",
    re.I,
)


def _trim_statement(flat: str, match: re.Match) -> str:
    end = match.end()
    limited = re.match(r"\.\s*Ltd\.?", flat[end : end + 8], re.I)
    if limited:
        end += limited.end()
    sentence = flat[match.start() : end]
    cut = _HEADING_CUT.search(sentence)
    if cut:
        sentence = sentence[: cut.start()]
    return sentence.strip(" .;|")


def _disclaimers(text: str) -> DeclarationSection:
    found = []
    flat = re.sub(r"\s+", " ", text)
    for match in _DISCLAIMER.finditer(flat):
        sentence = _trim_statement(flat, match)
        if sentence and sentence.lower() not in {item.lower() for item in found}:
            found.append(sentence)
    if not found:
        return DeclarationSection(
            check_id="verify_disclaimers",
            title="Disclaimers and policy warnings",
            risk="Low",
            verify_note=(
                "Verify the artwork for disclaimers and policy warnings, "
                "including any statement that wastage does not guarantee quantity or authenticity."
            ),
            rows=(
                (
                    "Disclaimers",
                    "No disclaimer or policy warning was read.",
                    VERIFY,
                ),
            ),
        )
    return DeclarationSection(
        check_id="verify_disclaimers",
        title="Disclaimers and policy warnings",
        risk="Low",
        verify_note=VERIFY,
        rows=tuple((f"Statement {index}", sentence, VERIFY) for index, sentence in enumerate(found, start=1)),
    )


def _nutrient_line(item: dict) -> tuple[str, str, str]:
    nutrient = str(item.get("nutrient") or "").strip()
    amount = str(item.get("amount") or "").strip()
    unit = str(item.get("unit") or "").strip()
    quantity = " ".join(part for part in (amount, unit) if part)
    rda = str(item.get("rda") or "").strip()
    columns = item.get("rda_columns") or []
    if columns:
        extra = _rda_columns(columns)
        shown = ", ".join(part for part in (quantity, extra) if part)
    elif rda in {"**", "*"}:
        shown = f"{quantity}, ** (percent RDA not established)".strip(", ")
    elif rda:
        percent = rda if rda.endswith("%") else f"{rda}%"
        shown = f"{quantity}, {percent} RDA".strip(", ")
    else:
        shown = quantity or "Amount not read"
    return nutrient, shown, RETAIN


def _rda_columns(columns: list[dict]) -> str:
    parts = []
    for column in columns:
        name = " ".join(str(column.get("column") or "").split())
        raw = " ".join(str(column.get("value") or "").split())
        if not name or not raw:
            continue
        if raw == "**":
            parts.append(f"{name} **")
        else:
            shown = raw if str(raw).endswith("%") else f"{raw}%"
            parts.append(f"{name} {shown} RDA")
    return ", ".join(parts)


def _split_ingredients(text: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for character in text:
        if character in "([":
            depth += 1
        elif character in ")]":
            depth = max(0, depth - 1)
        if character == "," and depth == 0:
            piece = "".join(buf).strip()
            if piece:
                parts.append(piece)
            buf = []
        else:
            buf.append(character)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _grab(text: str, pattern: str) -> str:
    match = re.search(pattern, text, re.I | re.S)
    if match is None:
        return ""
    return re.sub(r"\s+", " ", match.group(1)).strip(" .|")


def _unique(values) -> list[str]:
    found = []
    for value in values:
        cleaned = re.sub(r"\s+", " ", str(value)).strip()
        if cleaned and cleaned.lower() not in {item.lower() for item in found}:
            found.append(cleaned)
    return found


def _compact_phone(value: str) -> str:
    return re.sub(r"[\s-]", "", value)


def _norm(value: str) -> str:
    return re.sub(r"[^a-z0-9]", "", value.lower())
