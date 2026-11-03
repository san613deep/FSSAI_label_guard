"""Run compendium extraction, classification, and comparison.

Gazette PDFs, Gazette JSON, and the document manifest are not written.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..extract_regulatory_pdf import project_root
from .classify import classify_extraction, default_provision_dir
from .compare import compare_compendium, default_comparison_dir
from .extract import (
    default_extraction_dir,
    default_manifest_path,
    extract_compendium_documents,
    load_manifest,
    select_compendium_records,
)
from .report import default_report_path, render_report, write_report


def run_compendium_pipeline(
    manifest_path: Path | None = None,
    *,
    extraction_dir: Path | None = None,
    provision_dir: Path | None = None,
    comparison_dir: Path | None = None,
    report_path: Path | None = None,
    original_provision_dir: Path | None = None,
    document_ids: tuple[str, ...] | None = None,
    write_report_file: bool = True,
) -> dict:
    """Extract and compare downloaded compendiums. The manifest is only read."""
    manifest_file = Path(manifest_path) if manifest_path else default_manifest_path()
    manifest = load_manifest(manifest_file)
    records, unavailable = select_compendium_records(manifest)
    notes_by_id = {record["document_id"]: record.get("notes") or "" for record in records}
    if document_ids is not None:
        wanted = set(document_ids)
        records = [record for record in records if record["document_id"] in wanted]

    extractions = extract_compendium_documents(
        manifest_file,
        Path(extraction_dir) if extraction_dir else default_extraction_dir(),
        document_ids=tuple(record["document_id"] for record in records),
    )
    classified = [
        classify_extraction(
            extraction,
            output_dir=Path(provision_dir) if provision_dir else default_provision_dir(),
        )
        for extraction in extractions
    ]
    gazette_dir = (
        Path(original_provision_dir)
        if original_provision_dir
        else project_root() / "data" / "regulatory_processed" / "provisions"
    )
    comparisons = []
    for item in classified:
        original = _read_original(gazette_dir, item.get("parent_document_id"))
        comparisons.append(
            compare_compendium(
                item,
                original,
                manifest_notes=notes_by_id.get(item["document_id"], ""),
                output_dir=Path(comparison_dir) if comparison_dir else default_comparison_dir(),
            )
        )
    report = render_report(extractions, classified, comparisons, unavailable)
    if write_report_file:
        write_report(Path(report_path) if report_path else default_report_path(), report)
    return {
        "extractions": extractions,
        "classified": classified,
        "comparisons": comparisons,
        "unavailable": unavailable,
        "report": report,
    }


def _read_original(directory: Path, document_id: str | None) -> dict | None:
    if not document_id:
        return None
    path = directory / f"{document_id}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    result = run_compendium_pipeline()
    for item in result["comparisons"]:
        counts = item["counts"]
        print(
            item["compendium_document_id"],
            counts["exact_text_matches"],
            counts["text_differences"],
            counts["compendium_only"],
            counts["original_only"],
            counts["unmatched_or_ambiguous"],
        )


if __name__ == "__main__":
    main()
