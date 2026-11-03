"""Compendium extraction, provenance, tables, and comparison tests."""

import json
from pathlib import Path

import fitz
import pytest

from modules.regulatory_ingestion.compendium.classify import classify_extraction
from modules.regulatory_ingestion.compendium.compare import compare_compendium
from modules.regulatory_ingestion.compendium.extract import (
    extract_compendium_documents,
    guard_output_dir,
    select_compendium_records,
)
from modules.regulatory_ingestion.compendium.extract import CompendiumProcessingError
from modules.regulatory_ingestion.extract_regulatory_pdf import project_root


ROOT = project_root()
MANIFEST_PATH = ROOT / "data" / "document_manifest.json"
MANIFEST_BYTES = MANIFEST_PATH.read_bytes()
GAZETTE_EXTRACTION = ROOT / "data" / "regulatory_processed" / "extracted_text"
GAZETTE_PROVISIONS = ROOT / "data" / "regulatory_processed" / "provisions"
GAZETTE_EXTRACTION_BYTES = {
    path.name: path.read_bytes() for path in GAZETTE_EXTRACTION.glob("*.json")
}
GAZETTE_PROVISION_BYTES = {
    path.name: path.read_bytes() for path in GAZETTE_PROVISIONS.glob("*.json")
}
PACKAGING_PDF = ROOT / "data/regulatory_raw/fssai/packaging/compendiums/Compendium_Packaging_(VI).pdf"
PACKAGING_PDF_BYTES = PACKAGING_PDF.read_bytes()


def _write_sample(path: Path) -> None:
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "CHAPTER 1", fontsize=12)
    page.insert_text((72, 100), "1. Short title and commencement.", fontsize=11)
    page.insert_text((90, 124), "(1) These regulations may be called the Example Regulations, 2020.", fontsize=11)
    page.insert_text((90, 148), '(a) "label" means any written matter on a package.', fontsize=11)
    page.insert_text((72, 190), "(1)", fontsize=11)
    page.insert_text((180, 190), "(2)", fontsize=11)
    page.insert_text((300, 190), "(3)", fontsize=11)
    page.insert_text((72, 214), "Tea", fontsize=11)
    page.insert_text((180, 214), "Leaf", fontsize=11)
    page.insert_text((300, 214), "1 mg", fontsize=11)
    second = document.new_page()
    second.insert_text((72, 72), "SCHEDULE I", fontsize=12)
    second.insert_text((72, 100), "Permitted amounts follow this schedule.", fontsize=11)
    document.save(path)
    document.close()


def _provision(document_id, provision_id, provision_type, printed, text, page):
    return {
        "provision_id": provision_id,
        "document_id": document_id,
        "provision_type": provision_type,
        "printed_number": printed,
        "text": text,
        "warnings": [],
        "pdf_page_start": page,
        "pdf_page_end": page,
    }


@pytest.fixture(scope="module")
def sample_extraction(tmp_path_factory):
    directory = tmp_path_factory.mktemp("sample-pdf")
    pdf_path = directory / "sample-compendium.pdf"
    _write_sample(pdf_path)
    output_dir = tmp_path_factory.mktemp("sample-extraction")
    record = {
        "document_id": "sample-compendium",
        "document_name": "Sample compendium",
        "document_type": "consolidated_compendium",
        "source_url": "https://www.fssai.gov.in/docs/food-law/regulations/sample-compendium.pdf",
        "local_file_path": pdf_path.name,
        "checksum_sha256": None,
        "version": "Version-I (01.01.2024)",
        "parent_document_id": "sample-original",
        "notes": "Flagged for comparison: Amend. No. 2, Date 2nd February 2025.",
    }
    from modules.regulatory_ingestion.extract_regulatory_pdf import sha256_file

    record["checksum_sha256"] = sha256_file(pdf_path)
    from modules.regulatory_ingestion.compendium.extract import extract_compendium_record

    return extract_compendium_record(record, root=directory, output_dir=output_dir)


def test_sample_extraction_preserves_provenance_pages_and_table_text(sample_extraction):
    assert sample_extraction["legal_verification"] == "not_verified"
    assert sample_extraction["legal_instrument"] is False
    assert sample_extraction["document_role"] == "reference_document"
    assert "can't be considered a legal document" in sample_extraction["disclaimer"]
    assert sample_extraction["version_label"] == "Version-I (01.01.2024)"
    assert sample_extraction["source_url"].startswith("https://www.fssai.gov.in/")
    assert sample_extraction["checksum_matches_manifest"] is True
    assert [page["pdf_page_number"] for page in sample_extraction["pages"]] == [1, 2]
    assert "CHAPTER 1" in sample_extraction["pages"][0]["selectable_text"]
    assert "(1)" in sample_extraction["pages"][0]["selectable_text"]
    assert "(2)" in sample_extraction["pages"][0]["selectable_text"]
    assert "(3)" in sample_extraction["pages"][0]["selectable_text"]
    text_blocks = [
        block
        for block in sample_extraction["pages"][0]["blocks"]
        if block["block_type"] == "text"
    ]
    assert text_blocks
    assert [block["reading_order"] for block in sample_extraction["pages"][0]["blocks"]] == list(
        range(1, len(sample_extraction["pages"][0]["blocks"]) + 1)
    )
    assert all(len(block["bbox"]) == 4 for block in text_blocks)


def test_sample_classification_separates_structure_and_flags_tables(sample_extraction):
    classified = classify_extraction(sample_extraction, output_dir=None)
    types = {item["provision_type"] for item in classified["provisions"]}
    assert {"heading", "regulation", "clause", "definition", "table", "schedule"} <= types
    table = next(item for item in classified["provisions"] if item["provision_type"] == "table")
    assert "uncertain_table_alignment" in table["warnings"]
    header = next(row for row in table["rows"] if row["row_kind"] == "header")
    assert [cell["text"] for cell in header["cells"]] == ["(1)", "(2)", "(3)"]
    assert all(len(cell["bbox"]) == 4 for cell in header["cells"])
    assert all(item["legal_verification"] == "not_verified" for item in classified["provisions"])
    assert all(item["legal_instrument"] is False for item in classified["provisions"])
    assert classified["source_checksum_sha256"] == sample_extraction["checksum_sha256"]


def test_comparison_categories_keep_both_page_references_and_do_not_decide():
    compendium_text = "These regulations may be called the Example Regulations, 2020 and they commence on publication."
    changed = "These regulations may be called the Example Regulations, 2020 and they commence on a later date."
    only_compendium = "This consolidated sentence appears only in the compendium reference text."
    only_gazette = "This Gazette sentence has no counterpart in the compendium reference text."
    classified = {
        "document_id": "sample-compendium",
        "parent_document_id": "sample-original",
        "original_filename": "sample-compendium.pdf",
        "source_url": "https://www.fssai.gov.in/sample-compendium.pdf",
        "source_checksum_sha256": "abc",
        "version_label": "Version-I (01.01.2024)",
        "disclaimer": "can't be considered a legal document",
        "provisions": [
            _provision("sample-compendium", "sample-compendium:0001", "regulation", "1", compendium_text, 2),
            _provision("sample-compendium", "sample-compendium:0002", "regulation", "2", changed, 3),
            _provision("sample-compendium", "sample-compendium:0003", "regulation", "9", only_compendium, 4),
            _provision("sample-compendium", "sample-compendium:0004", "unclassified", None, "unclear line", 5),
        ],
    }
    original = {
        "source_checksum_sha256": "def",
        "provisions": [
            _provision("sample-original", "sample-original:0001", "regulation", "1", compendium_text, 8),
            _provision("sample-original", "sample-original:0002", "regulation", "2", only_gazette, 9),
            _provision("sample-original", "sample-original:0003", "regulation", "4", only_gazette, 10),
            _provision("sample-original", "sample-original:0010", "regulation", "2", "Another Gazette regulation numbered 2 with different text.", 11),
        ],
    }
    # The duplicate number 2 makes that pair ambiguous; use a clean original for the main categories.
    original["provisions"].pop()
    result = compare_compendium(
        classified,
        original,
        manifest_notes="Flagged for comparison: Amend. No. 2, Date 2nd February 2025. FSSAI disclaimer follows.",
    )
    assert result["legal_verification"] == "not_verified"
    assert result["operative_wording"] == "not_decided"
    assert result["counts"]["exact_text_matches"] == 1
    assert result["counts"]["text_differences"] == 1
    assert result["counts"]["compendium_only"] == 1
    assert result["counts"]["original_only"] >= 1
    exact = result["exact_text_matches"][0]
    assert exact["compendium_pages"] == {"pdf_page_start": 2, "pdf_page_end": 2}
    assert exact["original_pages"] == {"pdf_page_start": 8, "pdf_page_end": 8}
    difference = result["text_differences"][0]
    assert difference["operative_wording"] == "not_decided"
    assert difference["compendium_pages"]["pdf_page_start"] == 3
    assert difference["original_pages"]["pdf_page_start"] == 9
    assert any("Amend. No. 2" in warning for warning in result["amendment_coverage_warnings"])
    assert any(item["reason"].startswith("A Gazette provision") for item in result["possible_missing_amendments"] if isinstance(item, dict))
    assert all(item["legal_verification"] == "not_verified" for item in result["exact_text_matches"])
    assert "verified" not in json.dumps(result["operative_wording"])


def test_multiple_original_matches_stay_ambiguous():
    text = "Shared wording that is long enough to be treated as the same comparison key for both records."
    classified = {
        "document_id": "sample-compendium",
        "parent_document_id": "sample-original",
        "original_filename": "sample.pdf",
        "source_url": "https://www.fssai.gov.in/sample.pdf",
        "source_checksum_sha256": "abc",
        "version_label": None,
        "disclaimer": "cannot be considered a legal document",
        "provisions": [_provision("sample-compendium", "sample-compendium:0001", "regulation", "1", text, 1)],
    }
    original = {
        "provisions": [
            _provision("sample-original", "sample-original:0001", "regulation", "1", text, 2),
            _provision("sample-original", "sample-original:0002", "section", "1", text, 3),
        ]
    }
    result = compare_compendium(classified, original)
    assert result["counts"]["exact_text_matches"] == 0
    assert result["counts"]["unmatched_or_ambiguous"] == 1
    assert result["unmatched_or_ambiguous"][0]["operative_wording"] == "not_decided"


def test_downloaded_records_skip_missing_pdfs_and_keep_chapters_separate():
    manifest = json.loads(MANIFEST_BYTES.decode("utf-8"))
    downloaded, unavailable = select_compendium_records(manifest)
    downloaded_ids = [record["document_id"] for record in downloaded]
    unavailable_ids = [record["document_id"] for record in unavailable]
    assert downloaded_ids[0] == "fssai-health-supplements-compendium"
    assert "fssai-labelling-display-compendium" in downloaded_ids
    assert "fssai-packaging-compendium" in downloaded_ids
    assert "fssai-advertising-claims-compendium" in downloaded_ids
    assert "fssai-food-products-additives-compendium-chapter-1" in downloaded_ids
    assert "fssai-food-products-additives-compendium-appendix-a" in downloaded_ids
    assert "fssai-food-products-additives-compendium-chapter-2-11" in unavailable_ids
    assert "fssai-contaminants-residues-compendium" not in downloaded_ids
    assert len(downloaded_ids) == len(set(downloaded_ids))


def test_gazette_directories_are_protected():
    with pytest.raises(CompendiumProcessingError):
        guard_output_dir(GAZETTE_EXTRACTION)
    with pytest.raises(CompendiumProcessingError):
        guard_output_dir(GAZETTE_PROVISIONS)


def test_packaging_compendium_provenance_against_real_pdf(tmp_path):
    output_dir = tmp_path / "extracted"
    extractions = extract_compendium_documents(
        MANIFEST_PATH,
        output_dir,
        document_ids=("fssai-packaging-compendium",),
    )
    result = extractions[0]
    assert result["original_filename"] == "Compendium_Packaging_(VI).pdf"
    assert result["version_label"] == "Version-VI (26.10.2026)"
    assert result["checksum_matches_manifest"] is True
    assert result["page_count"] == 15
    assert [page["pdf_page_number"] for page in result["pages"]] == list(range(1, 16))
    with fitz.open(PACKAGING_PDF) as document:
        assert result["pages"][0]["selectable_text"] == (document[0].get_text("text", sort=True) or "")
    classified = classify_extraction(result, output_dir=tmp_path / "provisions")
    original = json.loads((GAZETTE_PROVISIONS / "fssai-packaging-original.json").read_text(encoding="utf-8"))
    comparison = compare_compendium(classified, original, manifest_notes="No row on the packaging page has a listed Date after 26.10.2026.")
    assert comparison["legal_verification"] == "not_verified"
    assert comparison["operative_wording"] == "not_decided"
    assert comparison["version_label"] == "Version-VI (26.10.2026)"
    assert MANIFEST_PATH.read_bytes() == MANIFEST_BYTES
    assert PACKAGING_PDF.read_bytes() == PACKAGING_PDF_BYTES
    for name, original_bytes in GAZETTE_EXTRACTION_BYTES.items():
        assert (GAZETTE_EXTRACTION / name).read_bytes() == original_bytes
    for name, original_bytes in GAZETTE_PROVISION_BYTES.items():
        assert (GAZETTE_PROVISIONS / name).read_bytes() == original_bytes
