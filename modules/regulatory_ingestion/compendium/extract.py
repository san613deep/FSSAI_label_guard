"""Extract official FSSAI compendium PDFs into a separate directory.

The Gazette extraction files and the document manifest are only read.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..extract_regulatory_pdf import (
    extract_regulatory_pdf,
    project_root,
    sha256_file,
)


PRIORITY = (
    "fssai-health-supplements-compendium",
    "fssai-labelling-display-compendium",
    "fssai-packaging-compendium",
    "fssai-advertising-claims-compendium",
)

GROUP_PREFIXES = PRIORITY + ("fssai-food-products-additives-compendium",)

INDEX_DISCLAIMER = (
    "Compendium encompasses all amendments to the individual regulations "
    "notified in the Gazette of India for the purpose of providing ready "
    "reference to food business operators and consumers; and can't be "
    "considered a legal document. Each amendment in compendium is marked "
    "with the amendment number and the same are listed at the end of "
    "document. In case of any errors/overlapping in compendium, the original "
    "notifications/amendments would prevail for the same."
)
FOOD_PRODUCTS_DISCLAIMER = (
    "The Compendium encompasses all amendments to this regulation notified "
    "in the Gazette of India, consolidated chapter-wise for ready reference "
    "of food business operators and consumers, and cannot be considered a "
    "legal document. Each amendment in the compendium is marked with the "
    "amendment number, listed at the end of the document. In case of any "
    "errors or overlap in the compendium, the original notifications/"
    "amendments would prevail."
)

ORIGINAL_EXTRACTION_DIR_NAME = "extracted_text"
ORIGINAL_PROVISION_DIR_NAME = "provisions"


class CompendiumProcessingError(Exception):
    """A compendium PDF could not be extracted without changing source records."""


def default_manifest_path() -> Path:
    return project_root() / "data" / "document_manifest.json"


def default_compendium_root() -> Path:
    return project_root() / "data" / "regulatory_processed" / "compendium"


def default_extraction_dir() -> Path:
    return default_compendium_root() / "extracted_text"


def disclaimer_for(document_id: str) -> str:
    if document_id.startswith("fssai-food-products-additives-compendium"):
        return FOOD_PRODUCTS_DISCLAIMER
    return INDEX_DISCLAIMER


def load_manifest(manifest_path: Path | None = None) -> dict:
    path = Path(manifest_path) if manifest_path else default_manifest_path()
    return json.loads(path.read_text(encoding="utf-8"))


def select_compendium_records(manifest: dict) -> tuple[list[dict], list[dict]]:
    """Return downloaded priority compendiums, then records with no PDF."""
    downloaded = []
    unavailable = []
    for record in manifest.get("documents", []):
        document_id = record.get("document_id") or ""
        if not document_id.startswith(GROUP_PREFIXES):
            continue
        if record.get("document_type") != "consolidated_compendium":
            continue
        if record.get("local_file_path") and record.get("checksum_sha256"):
            downloaded.append(record)
        else:
            unavailable.append(record)
    downloaded.sort(key=_priority_key)
    unavailable.sort(key=lambda record: record["document_id"])
    return downloaded, unavailable


def guard_output_dir(output_dir: Path) -> Path:
    """Refuse to write into the Gazette extraction or provision directories."""
    destination = Path(output_dir).resolve()
    processed = (project_root() / "data" / "regulatory_processed").resolve()
    forbidden = {
        processed / ORIGINAL_EXTRACTION_DIR_NAME,
        processed / ORIGINAL_PROVISION_DIR_NAME,
    }
    if destination in forbidden or any(parent in forbidden for parent in destination.parents):
        raise CompendiumProcessingError(
            f"Compendium output must stay outside the Gazette directories: {destination}"
        )
    return destination


def extract_compendium_documents(
    manifest_path: Path | None = None,
    output_dir: Path | None = None,
    *,
    project_root_path: Path | None = None,
    document_ids: tuple[str, ...] | None = None,
) -> list[dict]:
    """Extract every downloaded compendium PDF in the priority groups."""
    root = Path(project_root_path) if project_root_path else project_root()
    manifest = load_manifest(manifest_path)
    records, _unavailable = select_compendium_records(manifest)
    if document_ids is not None:
        wanted = set(document_ids)
        records = [record for record in records if record["document_id"] in wanted]
    destination = guard_output_dir(Path(output_dir) if output_dir else default_extraction_dir())
    extracted = []
    for record in records:
        extracted.append(
            extract_compendium_record(record, root=root, output_dir=destination)
        )
    return extracted


def extract_compendium_record(record: dict, *, root: Path, output_dir: Path) -> dict:
    local_file_path = record["local_file_path"]
    pdf_path = root / local_file_path
    result = extract_regulatory_pdf(
        pdf_path,
        document_id=record["document_id"],
        document_name=record.get("document_name"),
        source_url=record.get("source_url"),
        manifest_checksum_sha256=record.get("checksum_sha256"),
        local_file_path=local_file_path,
        output_dir=None,
    )
    if result.get("checksum_sha256") != sha256_file(pdf_path):
        raise CompendiumProcessingError(f"Checksum changed while reading {pdf_path}")
    if result.get("checksum_matches_manifest") is not True:
        raise CompendiumProcessingError(
            f"Stored checksum does not match the manifest for {record['document_id']}"
        )

    disclaimer = disclaimer_for(record["document_id"])
    page_text = "\n".join(page.get("selectable_text") or "" for page in result.get("pages", []))
    result["extractor"] = "modules.regulatory_ingestion.compendium"
    result["document_role"] = "reference_document"
    result["legal_instrument"] = False
    result["legal_verification"] = "not_verified"
    result["version_label"] = record.get("version")
    result["parent_document_id"] = record.get("parent_document_id")
    result["disclaimer"] = disclaimer
    result["disclaimer_in_pdf"] = _disclaimer_in_text(page_text)
    result["compendium_note"] = (
        "This file is an FSSAI compendium kept as a reference document. "
        "It is not a legal instrument, and its wording is not marked legally verified."
    )
    _write_json(output_dir / f"{record['document_id']}.json", result)
    result["output_path"] = (output_dir / f"{record['document_id']}.json").resolve().as_posix()
    return result


def _disclaimer_in_text(text: str) -> bool:
    lowered = text.lower()
    return (
        "can't be considered a legal document" in lowered
        or "cannot be considered a legal document" in lowered
    )


def _priority_key(record: dict) -> tuple:
    document_id = record["document_id"]
    try:
        rank = PRIORITY.index(document_id)
    except ValueError:
        rank = len(PRIORITY)
    return (rank, document_id)


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
