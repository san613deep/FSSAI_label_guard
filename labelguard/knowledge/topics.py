"""Tag a provision with the label topics it can support."""

from __future__ import annotations

import re

TOPIC_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ingredients", ("ingredient",)),
    ("nutrition", ("nutritional information", "nutrition information", "rda", "nutrient")),
    ("claims", ("claim", "advertisement", "misleading")),
    ("licence", ("fssai", "licence", "license")),
    ("veg_mark", ("vegetarian", "non-vegetarian", "non vegetarian")),
    ("net_quantity", ("net quantity", "net qty", "net content")),
    ("mrp", ("maximum retail price", "retail sale price", "mrp")),
    ("date_marking", ("best before", "date of manufacture", "use by", "expiry", "date marking")),
    ("batch", ("batch", "lot no", "lot number", "code number")),
    ("manufacturer", ("manufacturer", "marketer", "name and address", "packed by")),
    ("consumer_care", ("consumer care", "customer care", "complaint")),
    ("allergen", ("allergen",)),
    ("health_supplement", ("health supplement", "nutraceutical", "not for medicinal")),
    ("usage", ("recommended usage", "direction", "dosage")),
    ("warning", ("warning", "caution")),
    ("product_name", ("name of the food", "name of food")),
)


def tag_topics(text: str) -> list[str]:
    folded = text.lower()
    topics = [name for name, needles in TOPIC_RULES if any(needle in folded for needle in needles)]
    return topics or ["general"]


def tokens(text: str) -> set[str]:
    return {token for token in re.findall(r"[a-z0-9]+", text.lower()) if len(token) >= 3}
