"""Classify text the box reader already captured.

The text model may name claims, usage, and parties. It may not supply licence
numbers, nutrient amounts, or prices. A phrase is kept only when it is copied
from the label. This pass does not change regions, so the compliance checks
still see the same text as before.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from labelguard.llm.ollama import OllamaError, parse_json_object
from labelguard.schemas import ExtractedLabel

_LICENCE = re.compile(r"(?<!\d)(\d{14})(?!\d)")
_SPACE = re.compile(r"\s+")
_DISCLAIMER = re.compile(
    r"not intended to (?:diagnose|treat|cure|mitigate|prevent)|not for medicinal use",
    re.I,
)
_AGE_WORDS = ("infant", "child", "children", "adult", "adults", "elderly", "pregnant", "lactating")
_NON_NUTRIENT = re.compile(
    r"extract|glucosamine|msm|methylsulfonyl|chondroitin|boswellia|rosehip|ginger|curcuma|piper",
    re.I,
)
_KINDS = {
    "disease",
    "nutrient_function",
    "health",
    "nutrition_content",
    "marketing",
    "other",
}

_PROMPT = """You classify text that was already read from one food label.
Copy every phrase exactly from LABEL TEXT. Do not invent words, numbers, prices, dates, or licence numbers.
Do not return nutrient amounts or prices.

A claim is a health, nutrition, or marketing claim. A sentence that says the product is not intended to diagnose, treat, cure, or prevent disease is a warning, not a claim. If there is no claim, return an empty claims list.

Return JSON only. Keep each string short. unclassified may contain at most 4 items, and only text you cannot place. Do not list nutrient names, amounts, batch, date, MRP, or any text you already copied into the fields above.
{"claims":[{"text":"","kind":"health"}],
 "usage":{"directions":"","duration":"","age_groups":[],"serving_instruction":""},
 "warnings":{"text":"","storage":""},
 "parties":{"manufacturer_name":"","manufacturer_address":"","marketed_by_name":"","marketed_by_address":"","consumer_care":""},
 "unclassified":[{"text":"","reason":""}]}

VISION HINTS name regions. Use them only as a guide. Copy the words from LABEL TEXT.
VISION HINTS:
{hints}

LABEL TEXT:
{text}
"""


def classify_label(label: ExtractedLabel, client=None, text_model: str | None = None) -> dict:
    """Fill label.classified. Regions and warnings are left unchanged."""
    source = label.consumer_text
    classified = _from_reader(label, source)
    hints = _vision_hints(label)
    classified["vision_regions"] = [
        {"content_type": item["content_type"], "text": item["text"][:240]} for item in hints
    ]
    if not hints:
        classified["notes"].append(
            "Vision regions were not available. Classification used the box-reader text only."
        )
    else:
        classified["notes"].append(
            "Vision region types came from the extraction pass. Nutrient amounts, licences, and prices stayed on the box reader."
        )
    if client is None or not text_model or not source.strip():
        classified["notes"].append("The text model was not used. Usage and party lines were read by pattern where the heading was printed.")
        label.classified = classified
        return classified
    prompt = _PROMPT.replace("{hints}", _hint_block(hints) or "(none)").replace("{text}", _prose(label, source))
    try:
        raw = client.chat(text_model, prompt, json_mode=True, num_predict=1400)
    except OllamaError as exc:
        classified["notes"].append(f"The text model did not classify this label ({exc}).")
        label.classified = classified
        return classified
    payload = parse_json_object(raw) or {}
    if not payload:
        classified["notes"].append("The text model did not return usable JSON. Pattern readings were kept.")
        label.classified = classified
        return classified
    _apply_model(classified, payload, source)
    label.classified = classified
    return classified


def write_classified(path: Path, classified: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(classified, indent=2), encoding="utf-8")


def classified_rows(classified: dict) -> list[tuple[str, str, str, str]]:
    """Extraction-sheet rows. They do not replace the box-reader fields above them."""
    if not classified:
        return []
    rows: list[tuple[str, str, str, str]] = []
    status = "classified from extracted text"

    def add(field: str, value: str) -> None:
        cleaned = _squash(value)
        if cleaned:
            rows.append((f"Classified / {field}", cleaned, "", status))

    identity = classified.get("product_identity") or {}
    add("product name", identity.get("product_name", ""))
    add("net quantity", identity.get("net_quantity", ""))
    ingredients = classified.get("ingredients") or {}
    add("ingredients", ingredients.get("text", ""))
    nutrition = classified.get("nutrition") or {}
    for item in nutrition.get("rows") or []:
        if not isinstance(item, dict):
            continue
        nutrient = _squash(str(item.get("nutrient") or ""))
        amount = _squash(str(item.get("amount") or ""))
        unit = _squash(str(item.get("unit") or ""))
        if nutrient and amount:
            add(f"nutrition / {nutrient}", f"{amount} {unit}".strip())
    for claim in classified.get("claims") or []:
        if isinstance(claim, dict):
            add(f"claim / {claim.get('kind') or 'other'}", str(claim.get("text") or ""))
    usage = classified.get("usage") or {}
    add("usage directions", usage.get("directions", ""))
    add("usage duration", usage.get("duration", ""))
    ages = ", ".join(usage.get("age_groups") or [])
    add("age groups", ages)
    warnings = classified.get("warnings") or {}
    add("warnings", warnings.get("text", ""))
    add("storage", warnings.get("storage", ""))
    parties = classified.get("parties") or {}
    add("licences", ", ".join(parties.get("licences") or []))
    add("manufacturer", parties.get("manufacturer_name", ""))
    add("manufacturer address", parties.get("manufacturer_address", ""))
    add("marketed by", parties.get("marketed_by_name", ""))
    add("marketed-by address", parties.get("marketed_by_address", ""))
    variable = classified.get("variable_fields") or {}
    for key in ("batch", "date_marking", "mrp", "unit_price"):
        add(key, variable.get(key, ""))
    for item in classified.get("unclassified") or []:
        if isinstance(item, dict):
            add("unclassified", str(item.get("text") or ""))
    return rows


def _from_reader(label: ExtractedLabel, source: str) -> dict:
    reader = _text_from(label, {"pdf_reader", "native"})
    body = reader or source
    nutrition_rows = []
    footnote = ""
    for region in label.consumer_regions:
        if region.source == "vision":
            continue
        for item in region.nutrition_rows:
            nutrient = _squash(str(item.get("nutrient") or ""))
            amount = _squash(str(item.get("amount") or ""))
            if nutrient and amount:
                nutrition_rows.append(
                    {
                        "nutrient": nutrient,
                        "amount": amount,
                        "unit": _squash(str(item.get("unit") or "")),
                        "rda": _squash(str(item.get("rda") or "")),
                        "source": "pdf_reader",
                    }
                )
        if region.panel == "footnote" and region.text.strip() and not footnote:
            footnote = _squash(region.text)
    ingredients = _first_text(label, "ingredients") or _ingredients_from_text(body)
    net_quantity = _first_text(label, "net_quantity")
    directions = _sentence_after(_first_text(label, "usage") or body, r"Recommended Usage(?: Level)?")
    duration = _sentence_after(body, r"Duration of Usage")
    storage = _storage(body)
    warning = _warnings(body)
    manufactured_name, manufactured_address, marketed_name, marketed_address = _parties(label, body)
    return {
        "product_identity": {
            "product_name": label.product_name,
            "brand": "",
            "net_quantity": net_quantity,
            "veg_mark": _first_text(label, "veg_mark"),
            "source": "pdf_reader",
        },
        "ingredients": {"text": ingredients, "items": _items(ingredients), "source": "pdf_reader"},
        "nutrition": {
            "serving_size": _sentence_after(body, r"Serving Size") or "",
            "rows": nutrition_rows,
            "footnote": footnote,
            "non_nutrient_rows": [row["nutrient"] for row in nutrition_rows if _NON_NUTRIENT.search(row["nutrient"])],
            "source": "pdf_reader",
        },
        "claims": [],
        "usage": {
            "directions": directions,
            "duration": duration,
            "age_groups": _ages(body),
            "serving_instruction": _sentence_after(body, r"Serving Size"),
            "source": "code",
        },
        "warnings": {"text": warning, "storage": storage, "source": "code"},
        "parties": {
            "licences": _LICENCE.findall(body),
            "manufacturer_name": manufactured_name,
            "manufacturer_address": manufactured_address,
            "marketed_by_name": marketed_name,
            "marketed_by_address": marketed_address,
            "consumer_care": _contact(body),
            "source": "pdf_reader",
        },
        "variable_fields": {
            "batch": _blank_or_code(body, r"Batch(?:\s+No\.?)?"),
            "date_marking": _blank_or_code(body, r"(?:Mfg\.?\s*Date|Use by|Best before)"),
            "mrp": _blank_or_code(body, r"M\.?\s*R\.?\s*P\.?"),
            "unit_price": _blank_or_code(body, r"\bUSP\b"),
            "source": "pdf_reader",
        },
        "unclassified": [],
        "vision_regions": [],
        "notes": [],
    }


def _apply_model(classified: dict, payload: dict, source: str) -> None:
    for item in payload.get("claims") or []:
        if not isinstance(item, dict):
            continue
        text = _squash(str(item.get("text") or ""))
        if not text or not _quoted(text, source) or _DISCLAIMER.search(text):
            if text and not _quoted(text, source) and len(classified["unclassified"]) < 8:
                classified["unclassified"].append({"text": text, "reason": "not printed on the label"})
            continue
        kind = str(item.get("kind") or "other").strip().lower()
        if kind not in _KINDS:
            kind = "other"
        classified["claims"].append({"text": text, "kind": kind, "source": "model"})
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    for key in ("directions", "duration", "serving_instruction"):
        value = _squash(str(usage.get(key) or ""))
        if value and _quoted(value, source):
            classified["usage"][key] = value
            classified["usage"]["source"] = "model"
        elif value:
            classified["unclassified"].append({"text": value, "reason": f"usage {key} was not printed"})
    ages = []
    for item in usage.get("age_groups") or []:
        word = _squash(str(item)).lower()
        if word in _AGE_WORDS and re.search(rf"\b{re.escape(word)}\b", source, re.I):
            ages.append(word)
    if ages:
        classified["usage"]["age_groups"] = _unique(ages)
    warnings = payload.get("warnings") if isinstance(payload.get("warnings"), dict) else {}
    for key in ("text", "storage"):
        value = _squash(str(warnings.get(key) or ""))
        if value and _quoted(value, source):
            classified["warnings"][key] = value
            classified["warnings"]["source"] = "model"
        elif value:
            classified["unclassified"].append({"text": value, "reason": f"warning {key} was not printed"})
    parties = payload.get("parties") if isinstance(payload.get("parties"), dict) else {}
    for key in (
        "manufacturer_name",
        "manufacturer_address",
        "marketed_by_name",
        "marketed_by_address",
        "consumer_care",
    ):
        value = _squash(str(parties.get(key) or ""))
        value = _LICENCE.sub("", value).strip(" ,;|")
        if value and _quoted(value, source):
            classified["parties"][key] = value
        elif value:
            classified["unclassified"].append({"text": value, "reason": f"{key} was not printed"})
    for item in payload.get("unclassified") or []:
        if not isinstance(item, dict):
            continue
        text = _squash(str(item.get("text") or ""))
        if text and _quoted(text, source):
            classified["unclassified"].append(
                {"text": text, "reason": _squash(str(item.get("reason") or "model was unsure"))}
            )


def _vision_hints(label: ExtractedLabel) -> list[dict]:
    hints = []
    for region in label.consumer_regions:
        if region.source != "vision" or not region.text.strip():
            continue
        hints.append({"content_type": region.content_type, "text": _squash(region.text)[:500]})
    for section in getattr(label, "_vision_sections", []) or []:
        if not isinstance(section, dict):
            continue
        other = section.get("other") or {}
        for key in ("usage", "warnings", "storage", "consumer_care"):
            text = _squash(str(other.get(key) or ""))
            if text:
                hints.append({"content_type": key, "text": text[:500]})
        claims = section.get("claims") or []
        if claims:
            hints.append({"content_type": "claims", "text": _squash(" ".join(str(item) for item in claims))[:500]})
        ingredients = _squash(str(section.get("ingredients") or ""))
        if ingredients:
            hints.append({"content_type": "ingredients", "text": ingredients[:500]})
    return hints


def _prose(label: ExtractedLabel, source: str) -> str:
    """Text for the model, without the nutrition amount lines it must not re-read."""
    chunks = []
    for region in label.consumer_regions:
        if region.source == "vision" or region.content_type == "nutrition":
            continue
        text = _squash(region.text)
        if not re.search(r"[A-Za-z]{4,}", text):
            continue
        if re.fullmatch(r"[\d.\s%*]+(?:kcal|kj|mg|mcg|g|ml)?", text, re.I):
            continue
        chunks.append(text)
    prose = "\n".join(chunks)
    return (prose or source)[:8000]


def _hint_block(hints: list[dict]) -> str:
    return "\n".join(f"- {item['content_type']}: {item['text'][:180]}" for item in hints[:12])


def _text_from(label: ExtractedLabel, sources: set[str]) -> str:
    return "\n".join(
        region.text.strip()
        for region in label.consumer_regions
        if region.source in sources and region.text.strip()
    )


def _first_text(label: ExtractedLabel, content_type: str) -> str:
    for region in label.consumer_regions:
        if region.source == "vision":
            continue
        if region.content_type == content_type and region.text.strip():
            return _squash(region.text)
    return ""


def _quoted(value: str, source: str) -> bool:
    needle = _squash(value).lower()
    hay = _squash(source).lower()
    return bool(needle) and needle in hay


def _squash(value: str) -> str:
    return _SPACE.sub(" ", value or "").strip()


def _items(text: str) -> list[str]:
    body = re.sub(r"^ingredients?\s*:\s*", "", text, flags=re.I)
    return [part.strip() for part in body.split(",") if part.strip()]


def _sentence_after(text: str, heading: str) -> str:
    match = re.search(heading + r"\s*[:.]?\s*", text, re.I)
    if not match:
        return ""
    rest = text[match.end() :]
    stop = re.search(
        r"\b(Duration of Usage|Recommended Usage|Serving Size|Serving per container|Nutritional Information|Ingredients|Warning|Not for medicinal)\b",
        rest,
        re.I,
    )
    chunk = rest[: stop.start()] if stop else rest[:160]
    sentence = re.split(r"(?<=[a-z])\.\s+", chunk, maxsplit=1)[0]
    return _squash(sentence).rstrip(" .")


def _sentence_matching(text: str, pattern: str) -> str:
    match = re.search(pattern, text, re.I)
    return _squash(match.group(0)) if match else ""


def _ingredients_from_text(text: str) -> str:
    match = re.search(
        r"Ingredients?\s*:\s*(.+?)(?=NOT FOR MEDICINAL|Nutritional Information|Manufactured by|Marketed by|$)",
        text,
        re.I | re.S,
    )
    return _squash(match.group(1)).rstrip(" .") if match else ""


def _storage(text: str) -> str:
    match = re.search(r"keep in a cool[^.|\n]{0,80}", text, re.I)
    if not match:
        return ""
    chunk = re.split(r"\b(?:Marketed by|Manufactured by|Contact us|Warning)\b", match.group(0), maxsplit=1, flags=re.I)[0]
    return _squash(chunk)


def _warnings(text: str) -> str:
    parts = []
    for pattern in (
        r"NOT FOR MEDICINAL USE",
        r"This product is not intended to diagnose, treat, cure, mitigate or prevent any disease",
        r"Warning:\s*Consult your doctor[^.]*",
        r"stored out of reach of children",
        r"not to be used as a substitute for a varied diet",
    ):
        found = _sentence_matching(text, pattern)
        if found and found not in parts:
            parts.append(found)
    return " ".join(parts)


def _contact(text: str) -> str:
    match = re.search(r"Contact us:\s*(.+?)(?=\||Lic|Toll Free|Email|Address as above|$)", text, re.I)
    return _squash(match.group(1)) if match else ""


def _parties(label: ExtractedLabel, body: str) -> tuple[str, str, str, str]:
    made = ("", "")
    sold = ("", "")
    for region in label.consumer_regions:
        if region.source == "vision" or region.content_type != "manufacturer":
            continue
        text = _squash(region.text)
        if re.match(r"Marketed by", text, re.I):
            sold = _split_party(text)
        elif re.match(r"Manufactured by", text, re.I):
            made = _split_party(text)
    if not made[0]:
        made = _split_party(_party_span(body, r"Manufactured by"))
    if not sold[0]:
        sold = _split_party(_party_span(body, r"Marketed by"))
    return made[0], made[1], sold[0], sold[1]


def _split_party(text: str) -> tuple[str, str]:
    body = re.sub(r"^(?:Manufactured|Marketed)\s+by\s*:\s*", "", text or "", flags=re.I)
    body = body.split("|")[0]
    body = _squash(re.sub(r"FSSAI\s*Lic\.?\s*No\.?", "", _LICENCE.sub("", body), flags=re.I).strip(" ,;"))
    match = re.search(r",\s*(?=\d|[A-Z]\s+\d)", body)
    if not match:
        return body, ""
    return _squash(body[: match.start()]), _squash(body[match.end() :])


def _party_span(text: str, heading: str) -> str:
    match = re.search(
        heading + r"\s*:\s*(.+?)(?=Marketed by|Manufactured by|Lic\.?\s*No|FSSAI|$)",
        text,
        re.I,
    )
    if not match:
        return ""
    return _squash(_LICENCE.sub("", match.group(1)).strip(" ,;|"))


def _ages(text: str) -> list[str]:
    found = []
    if re.search(r"\bfor adults\b", text, re.I):
        found.append("adults")
    if re.search(r"\bnot (?:recommended |to be used )?for children\b", text, re.I):
        found.append("children")
    return found


def _blank_or_code(text: str, heading: str) -> str:
    """A heading with no digits after it is blank. The next heading is not a value."""
    match = re.search(heading, text, re.I)
    if not match:
        return ""
    window = text[match.end() : match.end() + 28]
    window = re.split(r"\b(?:Mfg|Use by|Date|USP|MRP|Batch|Net)\b", window, maxsplit=1, flags=re.I)[0]
    if not re.search(r"\d", window):
        return ""
    if _LICENCE.search(window):
        return ""
    code = re.search(r"\d{1,4}(?:[./-]\d{1,2}){1,2}|\d+(?:\.\d+)?", window)
    return code.group(0) if code else ""


def _unique(items: list[str]) -> list[str]:
    seen = set()
    ordered = []
    for item in items:
        if item not in seen:
            seen.add(item)
            ordered.append(item)
    return ordered
