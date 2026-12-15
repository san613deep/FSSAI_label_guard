"""Keyword retrieval over the local provision store."""

from __future__ import annotations

import re

from labelguard.knowledge.topics import TOPIC_RULES, tokens
from labelguard.schemas import Provision


def category_applies(provision: Provision, category: str) -> bool:
    categories = set(provision.categories or [])
    if not categories or "all" in categories:
        return True
    if category == "other":
        return "general_packaged_food" in categories
    return category in categories


def retrieve(
    provisions: list[Provision],
    *,
    category: str,
    topics: list[str],
    query: str,
    limit: int = 8,
) -> list[Provision]:
    wanted = set(topics)
    query_tokens = tokens(query)
    scored: list[tuple[int, Provision]] = []
    for provision in provisions:
        if not category_applies(provision, category):
            continue
        score = 2 if provision.role == "operative" else 0
        score += 4 * len(wanted & set(provision.topics))
        score += min(6, len(query_tokens & tokens(f"{provision.provision_ref} {provision.text[:1200]}")))
        if _noisy_ref(provision.provision_ref):
            score -= 6
        lower = provision.text.lower()
        opening = lower[:500]
        for topic, needles in TOPIC_RULES:
            if topic not in wanted:
                continue
            useful = [needle for needle in needles if len(needle) > 4]
            if any(needle in opening for needle in useful):
                score += 6
            elif any(needle in lower for needle in useful):
                score += 1
        if score > 0:
            scored.append((score, provision))
    scored.sort(key=lambda item: (-item[0], item[1].page, item[1].id))
    chosen: list[Provision] = []
    for _score, provision in scored:
        if any(_near_duplicate(provision, kept) for kept in chosen):
            continue
        chosen.append(provision)
        if len(chosen) >= limit:
            break
    return chosen


def _noisy_ref(provision_ref: str) -> bool:
    title = provision_ref.split(",")[-1]
    words = re.findall(r"[A-Za-z]{2,}", title)
    if len(words) < 2:
        return True
    long_words = [word for word in words if len(word) >= 4]
    return len(long_words) < max(1, len(words) // 2)


def _near_duplicate(candidate: Provision, kept: Provision) -> bool:
    if candidate.provision_ref != kept.provision_ref:
        return False
    left = tokens(candidate.text[:800])
    right = tokens(kept.text[:800])
    if not left or not right:
        return False
    return len(left & right) / len(left | right) >= 0.75
