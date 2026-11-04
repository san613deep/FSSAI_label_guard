"""Build the provision registry from parsed Gazette and compendium provisions.

Inputs are read and registry files are written under data/verified_provisions.
Parsed provision JSON, compendium results, amendment results, and PDFs are
left unchanged.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path

from .evidence_registry import attach_evidence

REGISTRY_NOTE = (
    "This registry organizes existing regulatory evidence so a later compliance "
    "engine can retrieve a provision and trace it to its source. It does not "
    "verify that any provision is legally in force. Compendium records are "
    "reference evidence. Unresolved amendment evidence is not applied as operative law."
)


def project_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_output_dir() -> Path:
    return project_root() / "data" / "verified_provisions"


def _load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _guard_output_dir(path: Path, root: Path) -> Path:
    resolved = path.resolve()
    for forbidden in (
        root / "data" / "regulatory_processed",
        root / "data" / "regulatory_raw",
    ):
        forbidden_resolved = forbidden.resolve()
        if resolved == forbidden_resolved or forbidden_resolved in resolved.parents:
            raise ValueError(f"Registry output cannot be written to {resolved}")
    return resolved


def _relative(path: Path, root: Path) -> str:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.as_posix()


def assign_registry_ids(records: list[dict]) -> list[dict]:
    """Keep every input record. Identical provision ids stay separate."""
    counts = Counter(record.get("original_provision_id") for record in records)
    seen: Counter = Counter()
    for record in records:
        original = record.get("original_provision_id")
        if not original:
            seen[None] += 1
            record["registry_id"] = f"provision:missing:{record.get('source_document_id')}:{seen[None]}"
            record["duplicate_group"] = None
            record["duplicate_handling"] = None
            record.setdefault("registry_warnings", []).append("original_provision_id_missing")
            continue
        if counts[original] == 1:
            record["registry_id"] = f"provision:{original}"
            record["duplicate_group"] = None
            record["duplicate_handling"] = None
            continue
        seen[original] += 1
        record["registry_id"] = f"provision:{original}#{seen[original]}"
        record["duplicate_group"] = original
        record["duplicate_handling"] = "retained_separately"
    return records


def _document_fields(header: dict, manifest_document: dict | None) -> dict:
    manifest_document = manifest_document or {}
    header_checksum = header.get("source_checksum_sha256")
    manifest_checksum = manifest_document.get("checksum_sha256")
    warnings: list[str] = []
    if header_checksum and manifest_checksum and header_checksum != manifest_checksum:
        warnings.append("checksum_mismatch_preserved")
    header_url = header.get("source_url")
    manifest_url = manifest_document.get("source_url")
    if header_url and manifest_url and header_url != manifest_url:
        warnings.append("source_url_mismatch_preserved")
    version = header.get("version_label")
    if version is None:
        version = manifest_document.get("version")
    return {
        "source_document_name": header.get("document_name"),
        "manifest_document_name": manifest_document.get("document_name"),
        "source_url": header_url,
        "manifest_source_url": manifest_url,
        "local_source_path": manifest_document.get("local_file_path"),
        "checksum_sha256": header_checksum,
        "manifest_checksum_sha256": manifest_checksum,
        "version": version,
        "publication_date": manifest_document.get("publication_date"),
        "effective_date": manifest_document.get("effective_date"),
        "manifest_legal_status": manifest_document.get("legal_status"),
        "manifest_verification_status": manifest_document.get("verification_status"),
        "registry_warnings": warnings,
    }


def _provision_record(header: dict, provision: dict, manifest_document: dict | None, source_path: str, index: int) -> dict:
    fields = _document_fields(header, manifest_document)
    evidence_type = "compendium_reference" if header.get("document_role") == "reference_document" else "gazette_provision"
    legal_instrument = header.get("legal_instrument")
    if "legal_instrument" in provision:
        legal_instrument = provision.get("legal_instrument")
    return {
        "registry_id": None,
        "original_provision_id": provision.get("provision_id"),
        "provision_number": provision.get("printed_number"),
        "term": provision.get("term"),
        "text": provision.get("text"),
        "provision_type": provision.get("provision_type"),
        "source_document_id": provision.get("document_id") or header.get("document_id"),
        "parent_document_id": provision.get("parent_document_id"),
        "parent_provision_id": provision.get("parent_provision_id"),
        "pdf_page_start": provision.get("pdf_page_start"),
        "pdf_page_end": provision.get("pdf_page_end"),
        "evidence_type": evidence_type,
        "source_type": header.get("document_role") or "gazette_provision",
        "is_reference_evidence": evidence_type == "compendium_reference",
        "legal_instrument": legal_instrument,
        "legal_verification": provision.get("legal_verification"),
        "disclaimer": header.get("disclaimer"),
        "disclaimer_in_pdf": header.get("disclaimer_in_pdf"),
        "warnings": list(provision.get("warnings") or []),
        "unresolved_status": None,
        "related_amendments": [],
        "related_comparisons": [],
        "conflicts": [],
        "source_record_path": source_path,
        "source_index": index,
        "duplicate_group": None,
        "duplicate_handling": None,
        **fields,
    }


def load_provision_records(root: Path | None = None) -> tuple[list[dict], dict]:
    root = root or project_root()
    manifest = _load_json(root / "data" / "document_manifest.json")
    documents = {item["document_id"]: item for item in manifest["documents"]}
    records: list[dict] = []
    input_files: list[str] = []
    for folder, kind in (
        (root / "data" / "regulatory_processed" / "provisions", "gazette"),
        (root / "data" / "regulatory_processed" / "compendium" / "provisions", "compendium"),
    ):
        for path in sorted(folder.glob("*.json")):
            header = _load_json(path)
            relative = _relative(path, root)
            input_files.append(relative)
            manifest_document = documents.get(header.get("document_id"))
            for index, provision in enumerate(header.get("provisions") or []):
                record = _provision_record(header, provision, manifest_document, relative, index)
                record["input_kind"] = kind
                records.append(record)
    assign_registry_ids(records)
    return records, {
        "documents": documents,
        "input_files": input_files,
        "manifest_document_count": len(documents),
    }


def _write_json(path: Path, payload: dict, *, pretty: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    if pretty:
        text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    else:
        text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    temporary.write_text(text, encoding="utf-8")
    temporary.replace(path)


def _summary(records: list[dict], evidence: list[dict], context: dict) -> dict:
    duplicate_groups = {record["duplicate_group"] for record in records if record.get("duplicate_group")}
    evidence_counts = Counter(item.get("evidence_type") for item in evidence)
    link_counts = Counter(item.get("link_status") for item in evidence)
    return {
        "schema_version": 1,
        "registry_kind": "evidence_index",
        "legal_verification": "not_verified",
        "note": REGISTRY_NOTE,
        "manifest_document_count": context["manifest_document_count"],
        "source_document_count": len(
            {record["source_document_id"] for record in records} | {item["source_document_id"] for item in evidence}
        ),
        "provision_record_count": len(records),
        "gazette_provision_count": sum(1 for record in records if record["evidence_type"] == "gazette_provision"),
        "compendium_provision_count": sum(1 for record in records if record["evidence_type"] == "compendium_reference"),
        "duplicate_groups_retained": len(duplicate_groups),
        "duplicate_records_retained": sum(1 for record in records if record.get("duplicate_handling") == "retained_separately"),
        "evidence_record_count": len(evidence),
        "evidence_counts": dict(evidence_counts),
        "link_counts": dict(link_counts),
        "input_files": context["input_files"] + context.get("evidence_input_files", []),
        "manifest_amendments_without_reconciliation_file": context.get(
            "manifest_amendments_without_reconciliation_file", []
        ),
    }


def build_registry(output_dir: Path | None = None) -> dict:
    root = project_root()
    destination = _guard_output_dir(Path(output_dir) if output_dir else default_output_dir(), root)
    records, context = load_provision_records(root)
    evidence, evidence_context = attach_evidence(root, records, context["documents"])
    context.update(evidence_context)
    summary = _summary(records, evidence, context)
    envelope = {
        "schema_version": 1,
        "legal_verification": "not_verified",
        "note": REGISTRY_NOTE,
        "records": records,
    }
    evidence_envelope = {
        "schema_version": 1,
        "legal_verification": "not_verified",
        "note": REGISTRY_NOTE,
        "records": evidence,
    }
    _write_json(destination / "provision_registry.json", envelope, pretty=False)
    _write_json(destination / "evidence_registry.json", evidence_envelope, pretty=False)
    _write_json(destination / "registry_summary.json", summary, pretty=True)
    summary["output_dir"] = str(destination)
    return summary


def main() -> None:
    summary = build_registry()
    print(
        f"provisions {summary['provision_record_count']} "
        f"evidence {summary['evidence_record_count']} "
        f"documents {summary['source_document_count']}"
    )
    print(f"output {summary['output_dir']}")


if __name__ == "__main__":
    main()
