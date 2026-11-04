"""Acquire official amendments and reconcile their instructions.

Principal Gazettes and compendium PDFs are only read.
"""

from __future__ import annotations

import json
from pathlib import Path

import fitz

from ..extract_regulatory_pdf import project_root
from .acquire import PRIORITY_IDS, acquire_amendments, default_manifest_path
from .reconcile import LEGAL_VERIFICATION, NOT_DECIDED, locate_wording, reconcile_amendment_text
from .report import default_report_path, render_report, write_report


def default_output_dir() -> Path:
    return project_root() / "data" / "regulatory_processed" / "amendments"


def run_amendment_pipeline(
    manifest_path: Path | None = None,
    *,
    output_dir: Path | None = None,
    report_path: Path | None = None,
    write_report_file: bool = True,
) -> dict:
    manifest_file = Path(manifest_path) if manifest_path else default_manifest_path()
    acquired = acquire_amendments(manifest_file)
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    targets = _comparison_targets(manifest)
    destination = Path(output_dir) if output_dir else default_output_dir()
    destination.mkdir(parents=True, exist_ok=True)
    reconciliations = []
    for item in acquired:
        record = reconcile_amendment_text(item.get("page_text") or [])
        record["document_id"] = item["document_id"]
        record["parent_document_id"] = item["parent_document_id"]
        record["filename"] = item.get("filename")
        record["source_url"] = item.get("source_url")
        record["checksum_sha256"] = item.get("checksum_sha256")
        record["page_count"] = item.get("page_count")
        record["download_status"] = item["download_status"]
        record["priority"] = item["document_id"] in PRIORITY_IDS
        _attach_locations(record, targets.get(item["parent_document_id"]))
        path = destination / f"{item['document_id']}.json"
        stored = {key: value for key, value in record.items() if key != "page_text"}
        path.write_text(json.dumps(stored, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        stored["output_path"] = path.resolve().as_posix()
        reconciliations.append(stored)
    report = render_report(reconciliations)
    if write_report_file:
        write_report(Path(report_path) if report_path else default_report_path(), report)
    return {"amendments": reconciliations, "report": report}


def _comparison_targets(manifest: dict) -> dict:
    by_parent: dict[str, dict] = {}
    for record in manifest["documents"]:
        local = record.get("local_file_path")
        if not local:
            continue
        if record.get("document_type") == "regulation":
            by_parent.setdefault(record["document_id"], {})["original"] = _pages(project_root() / local, record["document_id"])
        if record.get("document_type") == "consolidated_compendium" and record.get("parent_document_id"):
            parent = by_parent.setdefault(record["parent_document_id"], {})
            parent.setdefault("compendiums", []).append(
                _pages(project_root() / local, record["document_id"])
            )
    return by_parent


def _pages(path: Path, document_id: str) -> dict:
    if not path.is_file():
        return {"document_id": document_id, "filename": path.name, "pages": [], "available": False}
    document = fitz.open(path)
    try:
        pages = [
            {"pdf_page_number": index, "text": page.get_text("text", sort=True) or ""}
            for index, page in enumerate(document, start=1)
        ]
    finally:
        document.close()
    return {"document_id": document_id, "filename": path.name, "pages": pages, "available": True}


def _attach_locations(record: dict, target: dict | None) -> None:
    original = (target or {}).get("original")
    compendiums = (target or {}).get("compendiums") or []
    if original is None:
        record.setdefault("comparison_limits", []).append(
            "The parent regulation PDF is not in the library, so amendment wording was not paired with an original Gazette page."
        )
    if not compendiums:
        record.setdefault("comparison_limits", []).append(
            "No compendium PDF is stored for this parent, so no compendium page was compared."
        )
    for change in record["changes"]:
        change["original_regulation_pages"] = _find(original, change.get("original_wording"))
        change["amendment_wording_in_original_pages"] = _find(original, change.get("amendment_wording"))
        change["compendium_matches"] = []
        for compendium in compendiums:
            old_pages = _find(compendium, change.get("original_wording"))
            new_pages = _find(compendium, change.get("amendment_wording"))
            if old_pages or new_pages:
                change["compendium_matches"].append({
                    "document_id": compendium["document_id"],
                    "filename": compendium["filename"],
                    "original_wording_pages": old_pages,
                    "amendment_wording_pages": new_pages,
                })
        if change["compendium_matches"] and any(
            item["original_wording_pages"] and item["amendment_wording_pages"]
            for item in change["compendium_matches"]
        ):
            record["unresolved_conflicts"].append({
                "pdf_page_number": change["pdf_page_number"],
                "detected_operations": [change["change_type"]],
                "gazette_excerpt": change["gazette_excerpt"],
                "legal_verification": LEGAL_VERIFICATION,
                "applicability": NOT_DECIDED,
                "supersession": NOT_DECIDED,
                "reason": "Both the quoted original wording and the amendment wording appear in a compendium. Operative wording was not decided.",
            })
    record["counts"]["unresolved"] = len(record["unresolved_conflicts"])


def _find(target: dict | None, wording: str | None) -> list[int]:
    if not target or not target.get("available"):
        return []
    return locate_wording(target["pages"], wording)


def main() -> None:
    result = run_amendment_pipeline()
    downloaded = [item for item in result["amendments"] if item["download_status"] != "unavailable"]
    missing = [item for item in result["amendments"] if item["download_status"] == "unavailable"]
    print("downloaded", len(downloaded), "unavailable", len(missing))
    for item in missing:
        print("MISSING", item["document_id"], item.get("source_url"))


if __name__ == "__main__":
    main()
