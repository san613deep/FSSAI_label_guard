"""Draft wording from retrieved provisions. Citations outside that set are rejected."""

from __future__ import annotations

import re

from labelguard.analysis.checks import CheckOutcome, severity_for
from labelguard.analysis.citations import filter_provision_ids
from labelguard.analysis.sanitize import sanitize_suggestion
from labelguard.knowledge.retrieve import retrieve
from labelguard.llm.ollama import OllamaError, parse_json_object
from labelguard.report.excel import load_risk_guide, plain_text
from labelguard.schemas import ExtractedLabel, Finding, Provision

def build_findings(
    label: ExtractedLabel,
    category: str,
    outcomes: list[CheckOutcome],
    provisions: list[Provision],
    client=None,
    review_model: str | None = None,
) -> tuple[list[Finding], str, list[str]]:
    guide = load_risk_guide()
    retrieved = _retrieve_for_outcomes(outcomes, provisions, category, label)
    by_id = {item.id: item for item in retrieved}
    allowed = set(by_id)
    drafts, model_note = _drafts(label, category, outcomes, retrieved, client, review_model)
    findings: list[Finding] = []
    for outcome in outcomes:
        draft = drafts.get(outcome.check_id) or {}
        chosen = _choose_ids(outcome, draft, retrieved, allowed, provisions, category)
        for provision_id in chosen[0]:
            if provision_id not in by_id:
                match = next((item for item in provisions if item.id == provision_id), None)
                if match is not None:
                    by_id[provision_id] = match
                    allowed.add(provision_id)
        finding = _finding_from_outcome(outcome, draft, chosen, by_id, label.consumer_text, guide, model_note)
        if finding is not None:
            findings.append(finding)
    findings.extend(_extra_findings(drafts, outcomes, label, by_id, allowed, guide))
    regulations = []
    for provision in retrieved:
        if provision.regulation_name not in regulations:
            regulations.append(provision.regulation_name)
    return findings, model_note, regulations


def _retrieve_for_outcomes(outcomes, provisions, category, label) -> list[Provision]:
    collected: list[Provision] = []
    seen: set[str] = set()
    for outcome in outcomes:
        if outcome.check_id.startswith("extraction_"):
            continue
        query = f"{outcome.query}\n{outcome.evidence}\n{label.product_name}"
        for provision in retrieve(provisions, category=category, topics=outcome.topics, query=query, limit=4):
            if provision.id not in seen:
                seen.add(provision.id)
                collected.append(provision)
    return collected[:12]


def _drafts(label, category, outcomes, provisions, client, review_model) -> tuple[dict[str, dict], str]:
    if client is None or not review_model:
        return {}, "Local review model was not running, so suggested wording was not drafted by a model."
    prompt = _prompt(label, category, outcomes, provisions)
    try:
        raw = client.chat(review_model, prompt, json_mode=True)
    except OllamaError as exc:
        return {}, f"Local review model was not running ({exc}). Suggested wording was not drafted by a model."
    payload = parse_json_object(raw)
    if not payload:
        return {}, "The local model did not return a usable draft, so the checklist wording was kept."
    drafts = {}
    for item in payload.get("findings") or []:
        if isinstance(item, dict) and item.get("check_id"):
            drafts[str(item["check_id"])] = item
    if not drafts:
        return {}, "The local model did not return a usable draft, so the checklist wording was kept."
    return drafts, f"Suggested wording was drafted by the local model {review_model} from retrieved provisions."


def _choose_ids(
    outcome: CheckOutcome,
    draft: dict,
    retrieved: list[Provision],
    allowed: set[str],
    provisions: list[Provision] | None = None,
    category: str = "",
) -> tuple[list[str], str]:
    if outcome.check_id.startswith("extraction_"):
        return [], "No legal provision is cited. Compare this reading with the original artwork."
    pool = list(retrieved)
    if provisions:
        pool = retrieve(provisions, category=category, topics=outcome.topics, query=outcome.query, limit=8) or pool
        if outcome.check_id in {"rda_footnote", "mandatory_grammar"}:
            targeted = [item for item in provisions if _subject_fits(outcome, item)]
            pool = targeted + pool
    fitting = [
        item
        for item in pool
        if _regulation_fits(outcome.topics, item.regulation_name) and _subject_fits(outcome, item)
    ]
    fitting.sort(key=lambda item: _citation_rank(outcome.topics, item))
    code_ids = [item.id for item in fitting if set(outcome.topics) & set(item.topics)][:2]
    if not code_ids:
        code_ids = [item.id for item in fitting[:2]]
    requested = [str(item) for item in (draft.get("provision_ids") or [])]
    if not requested:
        return code_ids, ""
    filtered = filter_provision_ids(requested, allowed)
    accepted = [item_id for item_id in filtered.ids if _subject_fits(outcome, by_id_from(pool, item_id))]
    if accepted:
        return accepted, filtered.note
    return code_ids, filtered.note


def by_id_from(pool: list[Provision], provision_id: str) -> Provision:
    for item in pool:
        if item.id == provision_id:
            return item
    return Provision(
        id=provision_id,
        regulation_name="",
        provision_ref="",
        text="",
        source_file="",
        page=0,
        categories=[],
        topics=[],
    )


def _subject_fits(outcome: CheckOutcome, provision: Provision) -> bool:
    """A citation has to be about the same subject as the check."""
    if provision is None:
        return False
    text = f"{provision.provision_ref} {provision.text[:1600]}".lower()
    name = provision.regulation_name.lower()
    if outcome.check_id == "rda_footnote":
        return "labelling" in name and "recommended dietary allowance" in text and "basis" in text
    if outcome.check_id == "mandatory_grammar":
        return (
            ("health supplement" in name or "nutraceutical" in name)
            and "varied diet" in text
            and "maida" not in text
            and "sweetener" not in provision.provision_ref.lower()
        )
    return True


def _finding_from_outcome(outcome, draft, chosen, by_id, label_text, guide, model_note) -> Finding:
    ids, citation_note = chosen
    if outcome.status == "present":
        return None
    deficiency = outcome.deficiency
    # The review model was collapsing this footnote to a single basis that the label does not state.
    if outcome.check_id == "rda_footnote":
        suggestion = outcome.suggested_wording
    else:
        suggestion = _clean(draft.get("suggested_wording")) or outcome.suggested_wording
    action = _clean(draft.get("corrective_action")) or outcome.corrective_action
    model_rationale = _clean(draft.get("rationale"))
    suggestion = sanitize_suggestion(suggestion, label_text)
    applicable, reference = _cite(ids, by_id, citation_note)
    risk = severity_for(outcome.check_id, outcome.risk)
    risk_line = _risk_line(risk, guide)
    rationale = f"{risk_line} {model_rationale or outcome.rationale}".strip()
    return Finding(
        label_element=outcome.element,
        applicable_regulation=applicable,
        existing_declaration=outcome.evidence or "Not found on the label.",
        deficiency=deficiency,
        suggested_wording=suggestion,
        corrective_action=action,
        risk_category=risk,
        rationale=rationale,
        reference=reference,
        provision_ids=ids,
    )


def _extra_findings(drafts, outcomes, label, by_id, allowed, guide) -> list[Finding]:
    known = {outcome.check_id for outcome in outcomes}
    extras: list[Finding] = []
    for check_id, draft in drafts.items():
        if check_id in known or len(extras) >= 4:
            continue
        quote = _clean(draft.get("existing_declaration")) or _clean(draft.get("evidence"))
        if not quote or _norm(quote) not in _norm(label.consumer_text) or len(_norm(quote)) < 12:
            continue
        filtered = filter_provision_ids([str(item) for item in (draft.get("provision_ids") or [])], allowed)
        if not filtered.ids:
            continue
        text = f"{quote} {_clean(draft.get('deficiency'))}"
        risk = "High" if re.search(r"\b(cure|cures|treat|treats|prevent|prevents|disease)\b", text, re.I) else "Low"
        applicable, reference = _cite(filtered.ids, by_id, filtered.note)
        extras.append(
            Finding(
                label_element=_clean(draft.get("element")) or "Additional label statement",
                applicable_regulation=applicable,
                existing_declaration=quote,
                deficiency=_clean(draft.get("deficiency")) or "The local model marked this statement for review.",
                suggested_wording=sanitize_suggestion(_clean(draft.get("suggested_wording")) or "Review this statement against the cited provision.", label.consumer_text),
                corrective_action=_clean(draft.get("corrective_action")) or "Confirm the statement against the cited provision before the label is approved.",
                risk_category=risk,
                rationale=_risk_line(risk, guide),
                reference=reference,
                provision_ids=filtered.ids,
            )
        )
    return extras


def _prompt(label: ExtractedLabel, category: str, outcomes: list[CheckOutcome], provisions: list[Provision]) -> str:
    checks = []
    for outcome in outcomes:
        if outcome.check_id.startswith("extraction_"):
            continue
        checks.append(
            {
                "check_id": outcome.check_id,
                "element": outcome.element,
                "status": outcome.status,
                "risk": outcome.risk,
                "evidence": outcome.evidence[:500],
            }
        )
    provision_lines = []
    for provision in provisions:
        provision_lines.append(
            f"- id: {provision.id}\n  ref: {provision.provision_ref}\n  regulation: {provision.regulation_name}\n  text: {provision.text[:900]}"
        )
    label_text = label.consumer_text[:6000]
    return f"""You draft food-label corrections. Use only the provisions listed below.
Every provision_ids value must be copied exactly from the provision ids. Do not invent clause numbers, licence numbers, nutrient values, prices, addresses, or dates.
If a value is not in the label text, tell the manufacturer to supply it.
Do not change whether a check is missing. The status below is already decided.

Product category: {category}
Product name: {label.product_name or "Not identified"}

Label text:
{label_text}

Checks:
{checks}

Provisions:
{chr(10).join(provision_lines)}

Return JSON:
{{"findings":[{{"check_id":"","deficiency":"","suggested_wording":"","corrective_action":"","rationale":"","provision_ids":[]}}]}}
"""


def _citation_rank(topics: list[str], provision: Provision) -> tuple:
    """Prefer the product standard over a commodity schedule when the topic is an ingredient."""
    name = provision.regulation_name.lower()
    ref = provision.provision_ref.lower()
    topic_set = set(topics)
    commodity = 1 if "schedule-ii" in ref or "maida" in ref else 0
    if topic_set & {"ingredients", "health_supplement"}:
        standard = 0 if "health supplement" in name or "nutraceutical" in name else 1
        return (standard, commodity, provision.page)
    if "warning" in topic_set:
        sweetener = 0 if "sweetener" in provision.text.lower() else 1
        return (sweetener, commodity, provision.page)
    return (commodity, 0, provision.page)


def _regulation_fits(topics: list[str], regulation_name: str) -> bool:
    """Claims cite the advertising rules. Ingredients and nutrition cite the product standards."""
    name = regulation_name.lower()
    topic_set = set(topics)
    if "claims" in topic_set and not topic_set & {"ingredients", "health_supplement"}:
        return "advertis" in name or "claim" in name
    if "warning" in topic_set and not topic_set & {"claims", "ingredients", "health_supplement"}:
        return "labelling" in name or "labeling" in name
    if topic_set & {"ingredients", "health_supplement", "nutrition", "allergen"}:
        return any(hint in name for hint in ("health supplement", "nutraceutical", "labelling", "labeling"))
    return True


def _display_ref(provision: Provision) -> str:
    """The stored heading sometimes joins an unrelated schedule title onto the sweetener rule."""
    opening = provision.text[:700].lower()
    if "sweetener" in opening and "maida" in provision.provision_ref.lower():
        return "Declaration for sweeteners"
    return provision.provision_ref


def _cite(ids: list[str], by_id: dict[str, Provision], note: str) -> tuple[str, str]:
    lines = []
    for provision_id in ids:
        provision = by_id.get(provision_id)
        if provision is None:
            continue
        lines.append(
            f"{provision.regulation_name}, {_display_ref(provision)} ({provision.source_file}, page {provision.page})"
        )
    text = "; ".join(lines) if lines else "Verification required — no retrieved provision accepted"
    if note:
        text = f"{text}. {note}" if lines else note
    text = plain_text(text)
    return text, text


def _risk_line(risk: str, guide: dict) -> str:
    item = guide.get(risk) or {}
    title = item.get("title") or risk
    definition = item.get("definition") or ""
    return f"{title}: {definition}".strip()


def _clean(value) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", value).casefold().strip()
