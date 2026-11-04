"""Registry provenance, reference evidence, unresolved amendments, and retrieval."""

import hashlib
import json
from pathlib import Path

import pytest

from modules.knowledge_base.provision_registry import assign_registry_ids, build_registry, project_root
from modules.knowledge_base.retrieval import load_index


ROOT = project_root()
LABELLING_PROVISIONS = ROOT / "data" / "regulatory_processed" / "provisions" / "fssai-labelling-display-original.json"
LABELLING_COMPARISON = (
    ROOT / "data" / "regulatory_processed" / "compendium" / "comparisons" / "fssai-labelling-display-compendium.json"
)
LABELLING_AMENDMENT = (
    ROOT / "data" / "regulatory_processed" / "amendments" / "fssai-labelling-display-amendment-5.json"
)
PACKAGING_PROVISIONS = ROOT / "data" / "regulatory_processed" / "provisions" / "fssai-packaging-original.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _manifest_document(document_id: str) -> dict:
    manifest = json.loads((ROOT / "data" / "document_manifest.json").read_text(encoding="utf-8"))
    return next(item for item in manifest["documents"] if item["document_id"] == document_id)


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    watched = (
        ROOT / "data" / "document_manifest.json",
        LABELLING_PROVISIONS,
        LABELLING_COMPARISON,
        LABELLING_AMENDMENT,
        PACKAGING_PROVISIONS,
    )
    before = {path.name: _sha256(path) for path in watched}
    output_dir = tmp_path_factory.mktemp("registry")
    summary = build_registry(output_dir)
    after = {path.name: _sha256(path) for path in watched}
    return output_dir, summary, before, after


def test_duplicate_provision_ids_are_retained_separately():
    records = [
        {"original_provision_id": "doc:0001", "source_document_id": "doc", "text": "first wording", "registry_warnings": []},
        {"original_provision_id": "doc:0001", "source_document_id": "doc", "text": "second wording", "registry_warnings": []},
    ]
    assign_registry_ids(records)
    assert records[0]["text"] == "first wording"
    assert records[1]["text"] == "second wording"
    assert records[0]["registry_id"] != records[1]["registry_id"]
    assert records[0]["duplicate_group"] == "doc:0001"
    assert records[1]["duplicate_handling"] == "retained_separately"


def test_registry_build_does_not_change_source_files(built):
    _output_dir, summary, before, after = built
    assert before == after
    assert "regulatory_processed" not in Path(summary["output_dir"]).parts
    assert summary["legal_verification"] == "not_verified"
    assert "legal-metrology-amendments" in summary["manifest_amendments_without_reconciliation_file"]


def test_registry_counts_match_source_provisions(built):
    _output_dir, summary, _before, _after = built
    total = 0
    for folder in (
        ROOT / "data" / "regulatory_processed" / "provisions",
        ROOT / "data" / "regulatory_processed" / "compendium" / "provisions",
    ):
        for path in folder.glob("*.json"):
            total += len(json.loads(path.read_text(encoding="utf-8"))["provisions"])
    assert summary["provision_record_count"] == total
    assert summary["duplicate_records_retained"] == 0


def test_provision_record_points_at_its_source_document(built):
    output_dir, _summary, _before, _after = built
    index = load_index(output_dir)
    source_file = json.loads(LABELLING_PROVISIONS.read_text(encoding="utf-8"))
    source = next(item for item in source_file["provisions"] if item.get("term") == "Act")
    manifest = _manifest_document(source["document_id"])
    found = index.find_by_provision_id(source["provision_id"])
    assert len(found) == 1
    record = found[0]
    assert record["source_document_id"] == "fssai-labelling-display-original"
    assert record["source_document_name"] == source_file["document_name"]
    assert record["text"] == source["text"]
    assert record["provision_type"] == source["provision_type"]
    assert record["provision_number"] == source["printed_number"]
    assert record["pdf_page_start"] == source["pdf_page_start"]
    assert record["pdf_page_end"] == source["pdf_page_end"]
    assert record["source_url"] == source_file["source_url"]
    assert record["local_source_path"] == manifest["local_file_path"]
    assert record["checksum_sha256"] == source_file["source_checksum_sha256"]
    assert record["publication_date"] == manifest["publication_date"]
    assert record["effective_date"] == manifest["effective_date"]
    assert record["legal_verification"] == "not_verified"
    assert record["evidence_type"] == "gazette_provision"
    assert record["is_reference_evidence"] is False
    assert record["legal_instrument"] is None
    assert index.get(record["registry_id"])["original_provision_id"] == source["provision_id"]


def test_compendium_records_stay_reference_evidence(built):
    output_dir, _summary, _before, _after = built
    index = load_index(output_dir)
    compendium = index.find_by_document_id("fssai-labelling-display-compendium")
    assert compendium
    assert all(record["evidence_type"] == "compendium_reference" for record in compendium)
    assert all(record["is_reference_evidence"] is True for record in compendium)
    assert all(record["legal_instrument"] is False for record in compendium)
    assert all(record["legal_verification"] == "not_verified" for record in compendium)
    assert all(record["source_type"] == "reference_document" for record in compendium)

    comparison = json.loads(LABELLING_COMPARISON.read_text(encoding="utf-8"))
    difference = comparison["text_differences"][0]
    gazette = index.find_by_provision_id(difference["original_provision_id"])[0]
    reference = index.find_by_provision_id(difference["compendium_provision_id"])[0]
    gazette_source = next(
        item
        for item in json.loads(LABELLING_PROVISIONS.read_text(encoding="utf-8"))["provisions"]
        if item["provision_id"] == difference["original_provision_id"]
    )
    compendium_source = next(
        item
        for item in json.loads(
            (ROOT / "data" / "regulatory_processed" / "compendium" / "provisions" / "fssai-labelling-display-compendium.json").read_text(encoding="utf-8")
        )["provisions"]
        if item["provision_id"] == difference["compendium_provision_id"]
    )
    assert gazette["text"] == gazette_source["text"]
    assert reference["text"] == compendium_source["text"]
    assert reference["is_reference_evidence"] is True
    evidence = index.find_evidence(
        evidence_type="compendium_comparison",
        document_id="fssai-labelling-display-compendium",
    )
    assert evidence
    assert all(item["operative_wording"] == "not_decided" for item in evidence)
    assert all(item["automatically_applied"] is False for item in evidence)
    assert all(item["is_reference_evidence"] is True for item in evidence)


def test_unresolved_amendments_are_not_applied(built):
    output_dir, _summary, _before, _after = built
    index = load_index(output_dir)
    source = json.loads(LABELLING_AMENDMENT.read_text(encoding="utf-8"))
    unresolved = index.find_evidence(
        evidence_type="unresolved_amendment",
        document_id="fssai-labelling-display-amendment-5",
    )
    assert len(unresolved) == len(source["unresolved_conflicts"])
    assert unresolved
    assert all(item["applicability"] == "not_decided" for item in unresolved)
    assert all(item["supersession"] == "not_decided" for item in unresolved)
    assert all(item["legal_verification"] == "not_verified" for item in unresolved)
    assert all(item["automatically_applied"] is False for item in unresolved)
    assert all(item["related_provision_ids"] == [] for item in unresolved)
    assert all(item["pdf_page_start"] == source["unresolved_conflicts"][item["source_index"]]["pdf_page_number"] for item in unresolved)
    changes = index.find_evidence(
        evidence_type="amendment_change",
        document_id="fssai-labelling-display-amendment-5",
    )
    assert all(item["automatically_applied"] is False for item in changes)
    assert all(item["applicability"] == "not_decided" for item in changes)


def test_missing_amendment_fields_stay_null(built):
    output_dir, _summary, _before, _after = built
    index = load_index(output_dir)
    missing = index.find_evidence(
        evidence_type="unavailable_amendment",
        document_id="fssai-food-products-additives-amendment-13",
    )
    assert len(missing) == 1
    record = missing[0]
    assert record["checksum_sha256"] is None
    assert record["pdf_page_start"] is None
    assert record["pdf_page_end"] is None
    assert record["text"] is None
    assert record["publication_date"] is None
    assert record["effective_date"] is None
    assert record["local_source_path"] is None
    assert record["automatically_applied"] is False
    assert record["link_status"] == "unavailable_source"
    assert record["legal_verification"] == "not_verified"


def test_amendment_without_extracted_change_is_kept(built):
    output_dir, _summary, _before, _after = built
    index = load_index(output_dir)
    rows = index.find_evidence(
        evidence_type="amendment_without_extracted_change",
        document_id="fssai-food-products-additives-amendment-83-corrigenda",
    )
    assert len(rows) == 1
    record = rows[0]
    assert record["text"] is None
    assert record["original_wording"] is None
    assert record["amendment_wording"] is None
    assert record["related_provision_ids"] == []
    assert record["automatically_applied"] is False
    assert record["applicability"] == "not_decided"
    assert record["legal_verification"] == "not_verified"
    assert record["pdf_page_start"] is None


def test_retrieval_finds_provision_by_id_number_and_keyword(built):
    output_dir, _summary, _before, _after = built
    index = load_index(output_dir)
    source = next(
        item
        for item in json.loads(LABELLING_PROVISIONS.read_text(encoding="utf-8"))["provisions"]
        if item.get("term") == "Act"
    )
    by_id = index.find_by_provision_id(source["provision_id"])
    assert len(by_id) == 1
    by_registry_id = index.get(by_id[0]["registry_id"])
    assert by_registry_id["text"] == source["text"]
    by_number = index.find_by_provision_number(source["printed_number"], document_id=source["document_id"])
    assert any(item["original_provision_id"] == source["provision_id"] for item in by_number)
    keyword_hits = index.search("Food Safety and Standards Act, 2006", document_id=source["document_id"])
    assert any(item["original_provision_id"] == source["provision_id"] for item in keyword_hits)
    assert index.search("   ") == []
    packaging = json.loads(PACKAGING_PROVISIONS.read_text(encoding="utf-8"))
    assert len(index.find_by_document_id("fssai-packaging-original")) == len(packaging["provisions"])
