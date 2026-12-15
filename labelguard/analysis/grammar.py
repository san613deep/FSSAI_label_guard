"""Flag grammar, spelling, and awkward phrasing. Do not rewrite the label."""

from __future__ import annotations

from labelguard.llm.ollama import OllamaError, parse_json_object
from labelguard.schemas import ExtractedLabel

_ISSUES = {"grammar", "spelling", "awkward"}

_PROMPT = """You check extracted food-label text for language problems.
Return JSON only:
{"flags":[{"text":"the exact words from the label","issue":"grammar|spelling|awkward","note":"what is wrong"}]}
Flag a mistake only when those exact words appear in the text below.
Do not rewrite the label. Do not invent text. If nothing is wrong, return {"flags":[]}.

Text:
"""


def flag_grammar(client, model: str | None, label: ExtractedLabel) -> list[dict]:
    text = _check_text(label)
    if not text or client is None or not model or not hasattr(client, "chat"):
        return []
    try:
        raw = client.chat(model, _PROMPT + text[:2500], json_mode=True, num_predict=300)
    except (OllamaError, TypeError, ValueError, AttributeError):
        return []
    payload = parse_json_object(raw) or {}
    flags = []
    folded = text.lower()
    for item in payload.get("flags") or []:
        if not isinstance(item, dict):
            continue
        quote = " ".join(str(item.get("text") or "").split())
        issue = str(item.get("issue") or "").strip().lower()
        note = " ".join(str(item.get("note") or "").split())
        if issue not in _ISSUES or not quote or quote.lower() not in folded:
            continue
        flags.append({"text": quote, "issue": issue, "note": note})
        if len(flags) >= 12:
            break
    return flags


def _check_text(label: ExtractedLabel) -> str:
    summary = label.structured_summary or {}
    parts = []
    identity = summary.get("product_identity") or {}
    parts.extend(str(identity.get(key) or "") for key in ("product_name", "brand"))
    parts.append(str(summary.get("ingredients") or ""))
    other = summary.get("other") or {}
    parts.extend(str(other.get(key) or "") for key in ("usage", "warnings", "storage"))
    for claim in summary.get("claims") or []:
        parts.append(str(claim))
    if not any(part.strip() for part in parts):
        parts.append(label.consumer_text[:2500])
    return "\n".join(part.strip() for part in parts if part.strip())
