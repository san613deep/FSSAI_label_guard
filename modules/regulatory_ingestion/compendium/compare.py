"""Compare compendium provisions with Gazette provisions.

The comparison records both page references. It does not choose which
wording is legally operative and it does not mark either text verified.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .classify import _is_version_heading
from .extract import guard_output_dir


LEGAL_VERIFICATION = "not_verified"
OPERATIVE_WORDING = "not_decided"
COMPARISON_METHOD = "normalized_text_and_printed_number_v1"

COMPENDIUM_STRUCTURAL = {
    "regulation",
    "clause",
    "definition",
    "table",
    "schedule",
    "appendix",
    "heading",
}
ORIGINAL_STRUCTURAL = {
    "regulation",
    "section",
    "clause",
    "sub_clause",
    "definition",
    "table",
    "schedule",
    "annexure",
    "chapter",
    "part",
    "paragraph",
    "numbered_list",
}
COMPATIBLE = {
    "regulation": {"regulation", "section", "paragraph", "numbered_list"},
    "clause": {"clause", "sub_clause"},
    "definition": {"definition"},
    "table": {"table"},
    "schedule": {"schedule"},
    "appendix": {"appendix", "annexure"},
    "heading": {"heading", "chapter", "part"},
}
EXCERPT_CHARACTERS = 240


def default_comparison_dir() -> Path:
    return guard_output_dir(
        Path(__file__).resolve().parents[3]
        / "data"
        / "regulatory_processed"
        / "compendium"
        / "comparisons"
    )


def compare_compendium(
    classified: dict,
    original: dict | None,
    *,
    manifest_notes: str = "",
    output_dir: Path | None = None,
) -> dict:
    """Compare one compendium with one Gazette provision file, if that file exists."""
    compendium_id = classified["document_id"]
    original_id = classified.get("parent_document_id")
    warnings = _amendment_warnings(manifest_notes)
    review = {
        "encoding_or_hindi_provisions": _review_count(classified, "encoding") + _review_count(classified, "hindi"),
        "uncertain_table_alignment": _review_count(classified, "uncertain_table_alignment"),
    }

    result = {
        "schema_version": 1,
        "comparison_method": COMPARISON_METHOD,
        "document_role": "reference_document",
        "legal_instrument": False,
        "legal_verification": LEGAL_VERIFICATION,
        "operative_wording": OPERATIVE_WORDING,
        "comparison_note": (
            "Exact text matches and differences are review evidence. "
            "Neither the compendium nor the Gazette wording is selected as operative, "
            "and neither is marked legally verified."
        ),
        "compendium_document_id": compendium_id,
        "original_document_id": original_id,
        "compendium_filename": classified.get("original_filename"),
        "compendium_source_url": classified.get("source_url"),
        "compendium_checksum_sha256": classified.get("source_checksum_sha256"),
        "version_label": classified.get("version_label"),
        "disclaimer": classified.get("disclaimer"),
        "amendment_coverage_warnings": warnings,
        "review_flags": review,
        "counts": {},
        "exact_text_matches": [],
        "text_differences": [],
        "compendium_only": [],
        "original_only": [],
        "possible_missing_amendments": list(warnings),
        "unmatched_or_ambiguous": [],
    }

    if original is None:
        structural = [
            item
            for item in classified["provisions"]
            if _structural_compendium(item) or item["provision_type"] in {"amendment_reference_entry", "disclaimer"}
        ]
        result["original_provisions_available"] = False
        result["counts"] = {
            "exact_text_matches": 0,
            "text_differences": 0,
            "compendium_only": len(structural),
            "original_only": 0,
            "possible_missing_amendments": len(warnings),
            "unmatched_or_ambiguous": _unclassified_count(classified),
        }
        result["compendium_only"] = [_side(item, "compendium") for item in structural]
        result["unmatched_or_ambiguous"] = [
            _ambiguous(item, "original_gazette_provisions_are_not_in_the_library")
            for item in classified["provisions"]
            if item["provision_type"] == "unclassified"
        ]
        result["limitations"] = [
            "No parsed Gazette provision file exists for the parent regulation. "
            "Compendium provisions were not paired with Gazette provisions."
        ]
        return _finish(result, output_dir)

    result["original_provisions_available"] = True
    result["original_checksum_sha256"] = original.get("source_checksum_sha256")
    pairs, ambiguous, compendium_only, used_original = _pair(classified, original)
    original_only = [
        item
        for item in original["provisions"]
        if item["provision_type"] in ORIGINAL_STRUCTURAL and item["provision_id"] not in used_original
    ]
    missing = [
        item
        for item in original_only
        if item["provision_type"] in {"regulation", "section"} and item.get("printed_number")
        and not _number_present(classified, item)
    ]
    result["exact_text_matches"] = [item for item in pairs if item["category"] == "exact_text_match"]
    result["text_differences"] = [item for item in pairs if item["category"] == "text_difference"]
    result["compendium_only"] = [_side(item, "compendium") for item in compendium_only]
    result["original_only"] = [_side(item, "original") for item in original_only]
    result["unmatched_or_ambiguous"] = ambiguous + [
        _ambiguous(item, "not_structurally_classified")
        for item in classified["provisions"]
        if item["provision_type"] == "unclassified"
    ]
    result["possible_missing_amendments"] = warnings + [
        _missing_candidate(item) for item in missing
    ]
    result["counts"] = {
        "exact_text_matches": len(result["exact_text_matches"]),
        "text_differences": len(result["text_differences"]),
        "compendium_only": len(result["compendium_only"]),
        "original_only": len(result["original_only"]),
        "possible_missing_amendments": len(result["possible_missing_amendments"]),
        "unmatched_or_ambiguous": len(result["unmatched_or_ambiguous"]),
    }
    result["limitations"] = [
        "Match keys ignore whitespace and printed compendium version labels. Stored source text is unchanged.",
        "A printed-number gap can come from parser segmentation as well as from text that is absent.",
        "Table columns follow left-to-right text positions and stay flagged for review.",
        "Hindi text and encoding-problem text stay out of the wording match.",
    ]
    return _finish(result, output_dir)


def _pair(classified: dict, original: dict):
    originals = [item for item in original["provisions"] if item["provision_type"] in ORIGINAL_STRUCTURAL]
    by_key: dict[str, list[dict]] = {}
    by_number: dict[tuple, list[dict]] = {}
    for item in originals:
        key = _match_key(item.get("text") or "")
        if len(key) >= 40:
            by_key.setdefault(key, []).append(item)
        number = item.get("printed_number")
        if number:
            by_number.setdefault((item["provision_type"], str(number)), []).append(item)

    pairs = []
    ambiguous = []
    compendium_only = []
    used = set()
    for item in classified["provisions"]:
        if item["provision_type"] in {"amendment_reference_entry", "disclaimer"}:
            compendium_only.append(item)
            continue
        if not _structural_compendium(item):
            continue
        key = _match_key(item.get("text") or "")
        text_hits = by_key.get(key, []) if len(key) >= 40 else []
        number_hits = _number_hits(by_number, item)
        if len(text_hits) > 1:
            ambiguous.append(_ambiguous(item, "multiple_original_texts_match", originals=text_hits))
            continue
        if len(text_hits) == 1:
            chosen = text_hits[0]
            if number_hits and chosen not in number_hits:
                ambiguous.append(_ambiguous(item, "text_and_printed_number_point_to_different_provisions", originals=number_hits))
                continue
            pairs.append(_pair_record(item, chosen, "exact_text_match"))
            used.add(chosen["provision_id"])
            continue
        if len(number_hits) == 1:
            chosen = number_hits[0]
            same_text = bool(key) and _match_key(chosen.get("text") or "") == key
            category = "exact_text_match" if same_text else "text_difference"
            pairs.append(_pair_record(item, chosen, category))
            used.add(chosen["provision_id"])
            continue
        if len(number_hits) > 1:
            ambiguous.append(_ambiguous(item, "multiple_original_provisions_share_the_printed_number", originals=number_hits))
            continue
        compendium_only.append(item)
    return pairs, ambiguous, compendium_only, used


def _number_hits(by_number: dict, item: dict) -> list[dict]:
    number = item.get("printed_number")
    if not number:
        return []
    compatible = COMPATIBLE.get(item["provision_type"], set())
    hits = []
    for original_type in compatible:
        hits.extend(by_number.get((original_type, str(number)), []))
    return hits


def _number_present(classified: dict, original: dict) -> bool:
    number = str(original.get("printed_number"))
    compatible = {
        compendium_type
        for compendium_type, original_types in COMPATIBLE.items()
        if original["provision_type"] in original_types
    }
    return any(
        item["provision_type"] in compatible and str(item.get("printed_number")) == number
        for item in classified["provisions"]
    )


def _pair_record(compendium: dict, original: dict, category: str) -> dict:
    record = {
        "category": category,
        "operative_wording": OPERATIVE_WORDING,
        "legal_verification": LEGAL_VERIFICATION,
        "compendium_provision_id": compendium["provision_id"],
        "original_provision_id": original["provision_id"],
        "compendium_provision_type": compendium["provision_type"],
        "original_provision_type": original["provision_type"],
        "compendium_printed_number": compendium.get("printed_number"),
        "original_printed_number": original.get("printed_number"),
        "compendium_pages": _pages(compendium),
        "original_pages": _pages(original),
        "compendium_text_excerpt": _excerpt(compendium.get("text") or ""),
        "original_text_excerpt": _excerpt(original.get("text") or ""),
        "review_flags": [],
    }
    if "uncertain_table_alignment" in compendium.get("warnings", []):
        record["review_flags"].append("uncertain_table_alignment")
    return record


def _side(item: dict, side: str) -> dict:
    return {
        "operative_wording": OPERATIVE_WORDING,
        "legal_verification": LEGAL_VERIFICATION,
        "provision_id": item["provision_id"],
        "document_id": item["document_id"],
        "side": side,
        "provision_type": item["provision_type"],
        "printed_number": item.get("printed_number"),
        "pages": _pages(item),
        "text_excerpt": _excerpt(item.get("text") or ""),
    }


def _ambiguous(item: dict, reason: str, originals: list[dict] | None = None) -> dict:
    return {
        "operative_wording": OPERATIVE_WORDING,
        "legal_verification": LEGAL_VERIFICATION,
        "reason": reason,
        "compendium_provision_id": item["provision_id"],
        "compendium_pages": _pages(item),
        "compendium_text_excerpt": _excerpt(item.get("text") or ""),
        "original_provision_ids": [original["provision_id"] for original in originals or []],
        "original_pages": [_pages(original) for original in originals or []],
    }


def _missing_candidate(item: dict) -> dict:
    return {
        "operative_wording": OPERATIVE_WORDING,
        "legal_verification": LEGAL_VERIFICATION,
        "reason": (
            "A Gazette provision with this printed number has no compendium provision "
            "with the same number. This is a review flag for a possible missing amendment "
            "or a parser gap. Neither wording is treated as operative."
        ),
        "original_provision_id": item["provision_id"],
        "printed_number": item.get("printed_number"),
        "original_pages": _pages(item),
        "original_text_excerpt": _excerpt(item.get("text") or ""),
    }


def _amendment_warnings(notes: str) -> list[str]:
    if not notes:
        return []
    markers = (
        "Flagged for comparison",
        "No row on",
        "No version or date",
        "This PDF prints the amendment-number list",
        "No amendment",
    )
    for marker in markers:
        start = notes.find(marker)
        if start < 0:
            continue
        end = notes.find(" FSSAI ", start)
        text = notes[start:end].strip() if end > start else notes[start:].strip()
        return [text] if text else []
    return []


def _structural_compendium(item: dict) -> bool:
    if item["provision_type"] not in COMPENDIUM_STRUCTURAL:
        return False
    if "running_header" in item.get("warnings", []):
        return False
    return True


def _review_count(classified: dict, token: str) -> int:
    return sum(1 for item in classified["provisions"] if any(token in warning for warning in item.get("warnings", [])))


def _unclassified_count(classified: dict) -> int:
    return sum(1 for item in classified["provisions"] if item["provision_type"] == "unclassified")


def _match_key(text: str) -> str:
    kept = []
    for line in text.splitlines():
        stripped = " ".join(line.split())
        if not stripped or _is_version_heading(stripped) or re.fullmatch(r"\d{1,3}", stripped):
            continue
        kept.append(stripped)
    return " ".join(kept).lower()


def _pages(item: dict) -> dict:
    return {
        "pdf_page_start": item.get("pdf_page_start"),
        "pdf_page_end": item.get("pdf_page_end"),
    }


def _excerpt(text: str) -> str:
    compact = " ".join(text.split())
    if len(compact) <= EXCERPT_CHARACTERS:
        return compact
    return compact[:EXCERPT_CHARACTERS]


def _finish(result: dict, output_dir: Path | None) -> dict:
    if output_dir is None:
        return result
    destination = guard_output_dir(output_dir)
    path = destination / f"{result['compendium_document_id']}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    result["output_path"] = path.resolve().as_posix()
    return result
