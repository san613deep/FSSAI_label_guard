"""Provenance, checksum, parent-link, and amendment comparison tests."""

import hashlib
import json

import fitz

from modules.regulatory_ingestion.amendments.gazette_meta import parse_gazette_identity
from modules.regulatory_ingestion.amendments.reconcile import locate_wording, reconcile_amendment_text
from modules.regulatory_ingestion.extract_regulatory_pdf import project_root


ROOT = project_root()
MANIFEST_PATH = ROOT / "data" / "document_manifest.json"
PRINCIPAL_IDS = (
    "fssai-act-original",
    "fssai-health-supplements-original",
    "fssai-labelling-display-original",
    "fssai-packaging-original",
    "fssai-advertising-claims-original",
)


def _manifest():
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _record(document_id):
    return next(item for item in _manifest()["documents"] if item["document_id"] == document_id)


def _sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_gazette_dates_come_only_from_explicit_wording():
    text = """
    NOTIFICATION
    New Delhi, the 24th March, 2026
    F. No. SS-T017/1/2023-Standard-FSSAI.—
    They shall come into force on the date of their publication in the Official Gazette.
    """
    identity = parse_gazette_identity(text)
    assert identity["publication_date"] == "2026-03-24"
    assert identity["effective_date"] == "2026-03-24"
    assert identity["regulation_number"] == "SS-T017/1/2023-Standard-FSSAI"
    assert identity["unresolved"] == []

    conflicting = text + "\nThey shall come into force on the 1st July, 2026."
    conflicted = parse_gazette_identity(conflicting)
    assert conflicted["effective_date"] is None
    assert "effective_date_has_both_a_stated_date_and_publication" in conflicted["unresolved"]

    undated = "The FSSAI listing Date is 24th March 2026. No dateline is printed."
    assert parse_gazette_identity(undated)["publication_date"] is None
    assert parse_gazette_identity(undated)["effective_date"] is None


def test_amendment_instructions_keep_both_wordings_and_stay_unverified():
    pages = [{
        "pdf_page_number": 2,
        "text": (
            'In regulation 4, for the words "tea leaf", the following words shall be substituted, namely: "coffee powder".\n\n'
            'After clause (b), the following clause shall be inserted, namely: "(c) honey".\n\n'
            'Clause (d) shall be omitted.\n\n'
            'The following note shall be added, namely: "See Schedule I".\n\n'
            'The entry shall be substituted and shall be omitted in the same sentence.'
        ),
    }]
    result = reconcile_amendment_text(pages)
    assert result["legal_verification"] == "not_verified"
    assert result["applicability"] == "not_decided"
    assert result["supersession"] == "not_decided"
    by_type = {item["change_type"]: item for item in result["changes"]}
    assert by_type["replaced"]["original_wording"] == "tea leaf"
    assert by_type["replaced"]["amendment_wording"] == "coffee powder"
    assert by_type["replaced"]["pdf_page_number"] == 2
    assert by_type["inserted"]["amendment_wording"] == "(c) honey"
    assert by_type["deleted"]["change_type"] == "deleted"
    assert by_type["added"]["amendment_wording"] == "See Schedule I"
    assert result["unresolved_conflicts"]
    assert all(item["legal_verification"] == "not_verified" for item in result["changes"])
    assert all(item["supersession"] == "not_decided" for item in result["unresolved_conflicts"])


def test_wording_locations_use_pdf_page_numbers():
    pages = [
        {"pdf_page_number": 4, "text": "tea leaf remains the example wording"},
        {"pdf_page_number": 5, "text": "coffee powder is the amended example wording"},
    ]
    assert locate_wording(pages, "tea leaf remains") == [4]
    assert locate_wording(pages, "coffee powder is") == [5]
    assert locate_wording(pages, "no such phrase here") == []


def test_priority_amendments_link_to_parents_and_match_checksums():
    expected = {
        "fssai-labelling-display-amendment-5": "fssai-labelling-display-original",
        "fssai-food-products-additives-amendment-84": "fssai-food-products-additives-original",
        "fssai-food-products-additives-amendment-83": "fssai-food-products-additives-original",
    }
    for document_id, parent in expected.items():
        record = _record(document_id)
        assert record["parent_document_id"] == parent
        assert record["document_type"] == "amendment"
        assert record["supersedes_document_id"] is None
        assert record["legal_status"] == "pending_verification"
        assert record["verification_status"] == "pending"
        assert "fssai.gov.in" in record["source_url"]
        assert "compendium" not in record["source_url"]
        assert record["local_file_path"]
        assert "/amendments/" in record["local_file_path"]
        pdf_path = ROOT / record["local_file_path"]
        assert pdf_path.name == record["local_file_path"].rsplit("/", 1)[-1]
        assert pdf_path.read_bytes()[:4] == b"%PDF"
        assert _sha256(pdf_path) == record["checksum_sha256"]
        with fitz.open(pdf_path) as document:
            assert document.page_count == record["page_count"]
        assert "FSSAI listing Date:" in record["notes"]
        assert "kept separate from publication_date and effective_date" in record["notes"]


def test_principal_pdfs_are_unchanged():
    manifest = _manifest()
    for document_id in PRINCIPAL_IDS:
        record = next(item for item in manifest["documents"] if item["document_id"] == document_id)
        pdf_path = ROOT / record["local_file_path"]
        assert _sha256(pdf_path) == record["checksum_sha256"]
        assert "/amendments/" not in record["local_file_path"]
