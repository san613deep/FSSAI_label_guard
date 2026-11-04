"""Attach amendment and compendium comparison evidence without choosing a winner.

Amendment changes have no provision id in the source JSON. A change is linked
to a Gazette provision only when the reconciliation record names a PDF page and
its original wording occurs in exactly one provision on that page. Every other
change stays unlinked. Nothing in this module is marked legally verified.
"""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _relative(path: Path, root: Path) -> str:
    return path.resolve().relative_to(root.resolve()).as_posix()


def _page_fields(value):
    if isinstance(value, dict) and ("pdf_page_start" in value or "pdf_page_end" in value):
        return value.get("pdf_page_start"), value.get("pdf_page_end"), value
    return None, None, value


def _overlaps(record: dict, pages: list) -> bool:
    if not pages:
        return False
    start = record.get("pdf_page_start")
    end = record.get("pdf_page_end")
    if start is None:
        return False
    if end is None:
        end = start
    return any(isinstance(page, int) and start <= page <= end for page in pages)


def _wording_in_text(record: dict, wording: str | None) -> bool:
    if not wording or sum(character.isalnum() for character in wording) < 12:
        return False
    text = record.get("text") or ""
    return " ".join(wording.split()).casefold() in " ".join(text.split()).casefold()


def _base_evidence(source_document_id: str, manifest_document: dict | None, source_path: str) -> dict:
    manifest_document = manifest_document or {}
    return {
        "source_document_id": source_document_id,
        "source_document_name": manifest_document.get("document_name"),
        "parent_document_id": manifest_document.get("parent_document_id"),
        "source_url": manifest_document.get("source_url"),
        "local_source_path": manifest_document.get("local_file_path"),
        "checksum_sha256": manifest_document.get("checksum_sha256"),
        "version": manifest_document.get("version"),
        "publication_date": manifest_document.get("publication_date"),
        "effective_date": manifest_document.get("effective_date"),
        "manifest_legal_status": manifest_document.get("legal_status"),
        "manifest_verification_status": manifest_document.get("verification_status"),
        "source_record_path": source_path,
        "legal_verification": "not_verified",
        "automatically_applied": False,
        "registry_warnings": [],
    }


def _link_change(change: dict, gazette_records: list[dict]) -> dict:
    pages = list(change.get("original_regulation_pages") or [])
    wording = change.get("original_wording")
    if not pages:
        return {"link_status": "unlinked", "link_reason": "no_original_provision_page", "related_provision_ids": []}
    if not wording or sum(character.isalnum() for character in wording) < 12:
        return {
            "link_status": "unlinked",
            "link_reason": "wording_too_short_to_identify_a_provision",
            "related_provision_ids": [],
        }
    matches = [
        record for record in gazette_records
        if _overlaps(record, pages) and _wording_in_text(record, wording)
    ]
    identifiers = [record["original_provision_id"] for record in matches]
    if len(matches) == 1:
        return {"link_status": "linked_to_provision", "link_reason": "page_and_original_wording", "related_provision_ids": identifiers, "matches": matches}
    if len(matches) > 1:
        return {
            "link_status": "conflict_multiple_provisions",
            "link_reason": "original_wording_matches_more_than_one_provision",
            "related_provision_ids": identifiers,
            "matches": matches,
        }
    return {"link_status": "unlinked", "link_reason": "wording_not_in_a_provision_on_the_named_page", "related_provision_ids": []}


def _remember_amendment(record: dict, evidence: dict, link: dict) -> None:
    relation = {
        "evidence_registry_id": evidence["registry_id"],
        "source_document_id": evidence["source_document_id"],
        "change_type": evidence.get("change_type"),
        "pdf_page_start": evidence.get("pdf_page_start"),
        "pdf_page_end": evidence.get("pdf_page_end"),
        "legal_verification": evidence.get("legal_verification"),
        "applicability": evidence.get("applicability"),
        "supersession": evidence.get("supersession"),
        "automatically_applied": False,
        "link_status": link["link_status"],
    }
    if link["link_status"] == "linked_to_provision":
        record["related_amendments"].append(relation)
        return
    record["conflicts"].append(relation)
    record["unresolved_status"] = "conflict_preserved"


def _attach_comparison(row_evidence: dict, by_original: dict[str, list[dict]]) -> None:
    identifiers = [item for item in row_evidence.get("related_provision_ids") or [] if item]
    missing = [item for item in identifiers if item not in by_original]
    if missing:
        row_evidence["registry_warnings"].append("comparison_provision_id_missing")
        if row_evidence["link_status"] == "reference_correspondence":
            row_evidence["link_status"] = "partial_provision_link"
    relation = {
        "evidence_registry_id": row_evidence["registry_id"],
        "category": row_evidence.get("comparison_category"),
        "operative_wording": row_evidence.get("operative_wording"),
        "legal_verification": row_evidence.get("legal_verification"),
        "is_reference_evidence": True,
        "resolved": False,
        "reason": row_evidence.get("reason"),
    }
    seen: set[str] = set()
    for provision_id in identifiers:
        if provision_id in seen:
            continue
        seen.add(provision_id)
        for record in by_original.get(provision_id, []):
            record["related_comparisons"].append(dict(relation))
            if row_evidence["link_status"] == "conflict_preserved":
                record["conflicts"].append(dict(relation))
                record["unresolved_status"] = "conflict_preserved"


def attach_evidence(root: Path, provisions: list[dict], documents: dict[str, dict]) -> tuple[list[dict], dict]:
    by_original: dict[str, list[dict]] = defaultdict(list)
    gazette_by_parent: dict[str, list[dict]] = defaultdict(list)
    for record in provisions:
        if record.get("original_provision_id"):
            by_original[record["original_provision_id"]].append(record)
        if record.get("evidence_type") == "gazette_provision":
            gazette_by_parent[record["source_document_id"]].append(record)

    evidence: list[dict] = []
    input_files: list[str] = []
    seen_ids: set[str] = set()

    def add(record: dict) -> None:
        record["registry_warnings"] = list(record.get("registry_warnings") or [])
        if isinstance(record.get("warnings"), list):
            record["warnings"] = list(record["warnings"])
        registry_id = record["registry_id"]
        if registry_id in seen_ids:
            record["duplicate_handling"] = "retained_separately"
            record["registry_id"] = f"{registry_id}#{len(seen_ids)}"
            record["registry_warnings"].append("evidence_registry_id_collision_preserved")
        seen_ids.add(record["registry_id"])
        evidence.append(record)

    amendment_dir = root / "data" / "regulatory_processed" / "amendments"
    amendment_ids = set()
    for path in sorted(amendment_dir.glob("*.json")):
        payload = _load_json(path)
        relative = _relative(path, root)
        input_files.append(relative)
        document_id = payload.get("document_id")
        amendment_ids.add(document_id)
        manifest_document = documents.get(document_id, {})
        base = _base_evidence(document_id, manifest_document, relative)
        records_before = len(evidence)
        if payload.get("parent_document_id"):
            base["parent_document_id"] = payload.get("parent_document_id")
        limits = list(payload.get("comparison_limits") or [])
        download_status = payload.get("download_status")
        if download_status == "unavailable":
            add({
                **base,
                "registry_id": f"evidence:{document_id}:unavailable",
                "evidence_type": "unavailable_amendment",
                "source_type": "amendment_gazette",
                "is_reference_evidence": False,
                "text": None,
                "original_wording": None,
                "amendment_wording": None,
                "pdf_page_start": None,
                "pdf_page_end": None,
                "checksum_sha256": payload.get("checksum_sha256"),
                "applicability": payload.get("applicability"),
                "supersession": payload.get("supersession"),
                "legal_verification": payload.get("legal_verification"),
                "download_status": download_status,
                "filename": payload.get("filename"),
                "source_url": payload.get("source_url") or base["source_url"],
                "link_status": "unavailable_source",
                "link_reason": "official_pdf_unavailable",
                "related_provision_ids": [],
                "warnings": limits,
                "source_index": None,
            })
        for index, change in enumerate(payload.get("changes") or []):
            link = _link_change(change, gazette_by_parent.get(base["parent_document_id"], []))
            record = {
                **base,
                "registry_id": f"evidence:{document_id}:change:{index}",
                "evidence_type": "amendment_change",
                "source_type": "amendment_gazette",
                "is_reference_evidence": False,
                "change_type": change.get("change_type"),
                "text": change.get("gazette_excerpt"),
                "original_wording": change.get("original_wording"),
                "amendment_wording": change.get("amendment_wording"),
                "pdf_page_start": change.get("pdf_page_number"),
                "pdf_page_end": change.get("pdf_page_number"),
                "original_regulation_pages": list(change.get("original_regulation_pages") or []),
                "amendment_wording_in_original_pages": list(change.get("amendment_wording_in_original_pages") or []),
                "compendium_page_hits": change.get("compendium_matches") or [],
                "applicability": change.get("applicability"),
                "supersession": change.get("supersession"),
                "legal_verification": change.get("legal_verification"),
                "download_status": download_status,
                "filename": payload.get("filename"),
                "source_url": payload.get("source_url") or base["source_url"],
                "link_status": link["link_status"],
                "link_reason": link["link_reason"],
                "related_provision_ids": link["related_provision_ids"],
                "warnings": limits,
                "source_index": index,
            }
            add(record)
            for match in link.get("matches") or []:
                _remember_amendment(match, record, link)
        for index, conflict in enumerate(payload.get("unresolved_conflicts") or []):
            record = {
                **base,
                "registry_id": f"evidence:{document_id}:unresolved:{index}",
                "evidence_type": "unresolved_amendment",
                "source_type": "amendment_gazette",
                "is_reference_evidence": False,
                "change_type": None,
                "detected_operations": list(conflict.get("detected_operations") or []),
                "text": conflict.get("gazette_excerpt"),
                "original_wording": None,
                "amendment_wording": None,
                "pdf_page_start": conflict.get("pdf_page_number"),
                "pdf_page_end": conflict.get("pdf_page_number"),
                "applicability": conflict.get("applicability"),
                "supersession": conflict.get("supersession"),
                "legal_verification": conflict.get("legal_verification"),
                "reason": conflict.get("reason"),
                "download_status": download_status,
                "filename": payload.get("filename"),
                "source_url": payload.get("source_url") or base["source_url"],
                "link_status": "unresolved",
                "link_reason": conflict.get("reason") or "amendment_instruction_unresolved",
                "related_provision_ids": [],
                "warnings": limits,
                "source_index": index,
            }
            add(record)
        if len(evidence) == records_before:
            add({
                **base,
                "registry_id": f"evidence:{document_id}:no-extracted-change",
                "evidence_type": "amendment_without_extracted_change",
                "source_type": "amendment_gazette",
                "is_reference_evidence": False,
                "text": None,
                "original_wording": None,
                "amendment_wording": None,
                "pdf_page_start": None,
                "pdf_page_end": None,
                "page_count": payload.get("page_count"),
                "checksum_sha256": payload.get("checksum_sha256"),
                "applicability": payload.get("applicability"),
                "supersession": payload.get("supersession"),
                "legal_verification": payload.get("legal_verification"),
                "download_status": download_status,
                "filename": payload.get("filename"),
                "source_url": payload.get("source_url") or base["source_url"],
                "link_status": "no_extracted_change",
                "link_reason": "reconciliation_file_contains_no_change_or_conflict",
                "related_provision_ids": [],
                "warnings": limits,
                "source_index": None,
            })

    comparison_dir = root / "data" / "regulatory_processed" / "compendium" / "comparisons"
    for path in sorted(comparison_dir.glob("*.json")):
        payload = _load_json(path)
        relative = _relative(path, root)
        input_files.append(relative)
        document_id = payload.get("compendium_document_id")
        manifest_document = documents.get(document_id, {})
        base = _base_evidence(document_id, manifest_document, relative)
        base["source_document_name"] = manifest_document.get("document_name")
        base["parent_document_id"] = payload.get("original_document_id")
        base["checksum_sha256"] = payload.get("compendium_checksum_sha256")
        base["version"] = payload.get("version_label")
        base["source_url"] = payload.get("compendium_source_url") or base["source_url"]
        base["legal_verification"] = payload.get("legal_verification")
        for index, warning in enumerate(payload.get("possible_missing_amendments") or []):
            text = warning if isinstance(warning, str) else json.dumps(warning, ensure_ascii=False)
            add({
                **base,
                "registry_id": f"evidence:{document_id}:coverage-warning:{index}",
                "evidence_type": "comparison_coverage_warning",
                "source_type": "compendium_comparison",
                "is_reference_evidence": True,
                "text": text,
                "pdf_page_start": None,
                "pdf_page_end": None,
                "operative_wording": payload.get("operative_wording"),
                "applicability": None,
                "supersession": None,
                "link_status": "unlinked",
                "link_reason": "coverage_warning_preserved_verbatim",
                "related_provision_ids": [],
                "source_index": index,
                "registry_warnings": ["coverage_warning_copied_verbatim_from_comparison"],
            })
        buckets = (
            ("exact_text_matches", "reference_correspondence"),
            ("text_differences", "reference_correspondence"),
            ("compendium_only", "one_source_only"),
            ("original_only", "one_source_only"),
            ("unmatched_or_ambiguous", "conflict_preserved"),
        )
        for bucket, link_status in buckets:
            for index, row in enumerate(payload.get(bucket) or []):
                if bucket in {"exact_text_matches", "text_differences"}:
                    related = [row.get("compendium_provision_id"), row.get("original_provision_id")]
                    comp_start, comp_end, comp_pages = _page_fields(row.get("compendium_pages"))
                    orig_start, orig_end, orig_pages = _page_fields(row.get("original_pages"))
                    pdf_start, pdf_end, pdf_pages = comp_start, comp_end, {"compendium_pages": comp_pages, "original_pages": orig_pages}
                    excerpts = {
                        "compendium_text_excerpt": row.get("compendium_text_excerpt"),
                        "original_text_excerpt": row.get("original_text_excerpt"),
                    }
                elif bucket in {"compendium_only", "original_only"}:
                    related = [row.get("provision_id")]
                    pdf_start, pdf_end, pdf_pages = _page_fields(row.get("pages"))
                    excerpts = {"compendium_text_excerpt": None, "original_text_excerpt": None, "text_excerpt": row.get("text_excerpt")}
                    if row.get("side") == "compendium":
                        excerpts["compendium_text_excerpt"] = row.get("text_excerpt")
                    elif row.get("side") == "original":
                        excerpts["original_text_excerpt"] = row.get("text_excerpt")
                else:
                    related = [row.get("compendium_provision_id"), *(row.get("original_provision_ids") or [])]
                    comp_start, comp_end, comp_pages = _page_fields(row.get("compendium_pages"))
                    pdf_start, pdf_end, pdf_pages = comp_start, comp_end, {
                        "compendium_pages": comp_pages,
                        "original_pages": row.get("original_pages"),
                    }
                    excerpts = {
                        "compendium_text_excerpt": row.get("compendium_text_excerpt"),
                        "original_text_excerpt": None,
                    }
                record = {
                    **base,
                    "registry_id": f"evidence:{document_id}:{bucket}:{index}",
                    "evidence_type": "compendium_comparison",
                    "source_type": "compendium_comparison",
                    "is_reference_evidence": True,
                    "comparison_category": row.get("category") or bucket,
                    "text": None,
                    "pdf_page_start": pdf_start,
                    "pdf_page_end": pdf_end,
                    "pdf_pages": pdf_pages,
                    "operative_wording": row.get("operative_wording"),
                    "legal_verification": row.get("legal_verification"),
                    "applicability": None,
                    "supersession": None,
                    "reason": row.get("reason"),
                    "link_status": link_status,
                    "link_reason": row.get("reason") or bucket,
                    "related_provision_ids": [item for item in related if item],
                    "source_index": index,
                    **excerpts,
                }
                add(record)
                _attach_comparison(record, by_original)

    missing_reconciliation = sorted(
        document_id
        for document_id, document in documents.items()
        if document.get("document_type") == "amendment" and document_id not in amendment_ids
    )
    return evidence, {
        "evidence_input_files": input_files,
        "manifest_amendments_without_reconciliation_file": missing_reconciliation,
    }
