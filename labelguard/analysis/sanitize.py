"""Remove quantities and long numbers that are not printed on the label."""

from __future__ import annotations

import re

LONG_NUMBER = re.compile(r"\b\d{5,}\b")
QUANTITY = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:kcal|kj|mcg|µg|ug|mg|g|ml|iu|%)\b",
    re.I,
)
MONEY = re.compile(r"(?:₹|Rs\.?|INR)\s*\d+(?:\.\d+)?", re.I)
PLACEHOLDER = "[manufacturer to supply the value]"


def sanitize_suggestion(text: str, label_text: str) -> str:
    if not text:
        return text
    folded = label_text.lower()

    def replace(match: re.Match[str]) -> str:
        found = match.group(0)
        if found.lower() in folded:
            return found
        return PLACEHOLDER

    cleaned = LONG_NUMBER.sub(replace, text)
    cleaned = QUANTITY.sub(replace, cleaned)
    cleaned = MONEY.sub(replace, cleaned)
    return cleaned
