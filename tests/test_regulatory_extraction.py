"""Page-by-page extraction tests for the five acquired FSSAI PDFs."""

import json
from pathlib import Path

import fitz
import pytest

from modules.regulatory_ingestion.extract_regulatory_pdf import (
    ADVERTISING_DOCUMENT_ID,
    GAZETTE_SECTION,
    PRESS_RELEASE_SECTION,
    PRINCIPAL_DOCUMENT_IDS,
    extract_principal_documents,
    extract_regulatory_pdf,
    project_root,
    sha256_file,
)
from modules.regulatory_ingestion.text_scripts import (
    SCRIPT_ENCODING_PROBLEM,
    SCRIPT_ENGLISH,
    SCRIPT_HINDI,
    classify_span,
)


ROOT = project_root()
MANIFEST_PATH = ROOT / "data" / "document_manifest.json"
MANIFEST_BYTES = MANIFEST_PATH.read_bytes()
PDF_BYTES = {
    record["document_id"]: (ROOT / record["local_file_path"]).read_bytes()
    for record in json.loads(MANIFEST_BYTES.decode("utf-8"))["documents"]
    if record["document_id"] in PRINCIPAL_DOCUMENT_IDS
}


@pytest.fixture(scope="module")
def principal_extractions(tmp_path_factory):
    output_dir = tmp_path_factory.mktemp("extracted_text")
    return extract_principal_documents(MANIFEST_PATH, output_dir, project_root_path=ROOT)


def _by_id(extractions):
    return {result["document_id"]: result for result in extractions}


def test_manifest_and_pdfs_are_not_modified(principal_extractions):
    assert MANIFEST_PATH.read_bytes() == MANIFEST_BYTES
    for document_id, original in PDF_BYTES.items():
        result = _by_id(principal_extractions)[document_id]
        assert (ROOT / result["local_file_path"]).read_bytes() == original


def test_five_principal_documents_are_extracted(principal_extractions):
    assert [result["document_id"] for result in principal_extractions] == list(
        PRINCIPAL_DOCUMENT_IDS
    )


@pytest.mark.parametrize("document_id", PRINCIPAL_DOCUMENT_IDS)
def test_provenance_page_count_and_numbering(principal_extractions, document_id):
    manifest = json.loads(MANIFEST_BYTES.decode("utf-8"))
    record = next(item for item in manifest["documents"] if item["document_id"] == document_id)
    result = _by_id(principal_extractions)[document_id]
    pdf_path = ROOT / record["local_file_path"]

    assert result["document_id"] == record["document_id"]
    assert result["original_filename"] == Path(record["local_file_path"]).name
    assert result["source_url"] == record["source_url"]
    assert result["checksum_sha256"] == sha256_file(pdf_path)
    assert result["checksum_sha256"] == record["checksum_sha256"]
    assert result["checksum_matches_manifest"] is True
    assert result["local_file_path"] == record["local_file_path"]

    for legal_field in ("publication_date", "effective_date", "legal_status", "regulation_number"):
        assert legal_field not in result

    with fitz.open(pdf_path) as document:
        assert result["page_count"] == document.page_count == record["page_count"]

    assert result["summary"]["total_pages"] == result["page_count"]
    assert result["summary"]["extracted_pages"] == result["page_count"]
    assert result["summary"]["empty_pages"] == []
    assert result["summary"]["low_text_pages"] == []
    assert result["summary"]["failed_pages"] == []
    assert [page["pdf_page_number"] for page in result["pages"]] == list(
        range(1, result["page_count"] + 1)
    )
    assert all(page["extraction_status"] == "extracted" for page in result["pages"])


@pytest.mark.parametrize("document_id", PRINCIPAL_DOCUMENT_IDS)
def test_selectable_text_and_blocks_are_complete(principal_extractions, document_id):
    result = _by_id(principal_extractions)[document_id]
    with fitz.open(ROOT / result["local_file_path"]) as document:
        assert len(result["pages"]) == document.page_count
        for index, page in enumerate(document):
            stored = result["pages"][index]
            assert stored["selectable_text"] == (page.get_text("text", sort=True) or "")
            raw_blocks = page.get_text("dict", sort=True)["blocks"]
            assert len(stored["blocks"]) == len(raw_blocks)
            assert [block["reading_order"] for block in stored["blocks"]] == list(
                range(1, len(stored["blocks"]) + 1)
            )
            for block, raw in zip(stored["blocks"], raw_blocks):
                assert len(block["bbox"]) == 4
                if raw.get("type") == 1:
                    assert block["block_type"] == "image"
                    assert "image" not in block
                else:
                    assert block["block_type"] == "text"
                    for line in block["lines"]:
                        assert line["text"] == "".join(span["text"] for span in line["spans"])
                        for span in line["spans"]:
                            assert isinstance(span["text"], str)
                            assert len(span["bbox"]) == 4

    output_path = Path(result["output_path"])
    assert output_path.is_file()
    reloaded = json.loads(output_path.read_text(encoding="utf-8"))
    assert reloaded["page_count"] == result["page_count"]
    assert reloaded["checksum_sha256"] == result["checksum_sha256"]


def test_english_and_hindi_stay_separate(principal_extractions):
    extracted = _by_id(principal_extractions)
    act = extracted["fssai-act-original"]
    assert "FOOD SAFETY AND STANDARDS ACT" in act["pages"][0]["english_text"]
    assert act["summary"]["encoding_warning_pages"] == []
    assert act["pages"][0]["hindi_text"] == ""

    labelling = extracted["fssai-labelling-display-original"]
    first = labelling["pages"][0]
    assert "EXTRAORDINARY" in first["english_text"]
    assert "असाधारण" in first["hindi_text"]
    assert "jftLV" not in first["hindi_text"]
    assert labelling["summary"]["encoding_warning_pages"] == []
    assert labelling["summary"]["symbol_font_pages"] == [24, 25, 45, 46]
    assert "\uf0b7" in labelling["pages"][23]["other_text"]
    assert "\u2022" not in labelling["pages"][23]["selectable_text"]

    nutraceuticals = extracted["fssai-health-supplements-original"]
    mojibake = nutraceuticals["pages"][0]["encoding_problem_text"]
    assert "jftLVªh laö Mhö ,yö&33004@99" in mojibake
    assert "jftLV" not in nutraceuticals["pages"][0]["hindi_text"]
    assert "jftLV" not in nutraceuticals["pages"][0]["english_text"]
    assert nutraceuticals["summary"]["encoding_warning_pages"]
    assert extracted["fssai-packaging-original"]["summary"]["encoding_warning_pages"]
    assert extracted["fssai-advertising-claims-original"]["summary"]["encoding_warning_pages"]


def test_advertising_press_release_keeps_pdf_page_numbers(principal_extractions):
    result = _by_id(principal_extractions)[ADVERTISING_DOCUMENT_ID]
    assert result["section_classification"] == "confirmed"
    assert result["sections"] == [
        {
            "section_id": PRESS_RELEASE_SECTION,
            "pdf_page_start": 1,
            "pdf_page_end": 1,
            "basis": (
                "PDF page 1 selectable text contains 'Press Release' and "
                "'Advertising and Claims'. The PDF page number is unchanged."
            ),
        },
        {
            "section_id": GAZETTE_SECTION,
            "pdf_page_start": 2,
            "pdf_page_end": result["page_count"],
            "basis": (
                "PDF page 2 selectable text contains 'EXTRAORDINARY' and "
                "'PUBLISHED BY AUTHORITY', the Gazette cover. Following pages "
                "remain part of that notification. PDF page numbers are unchanged."
            ),
        },
    ]
    assert result["pages"][0]["section_id"] == PRESS_RELEASE_SECTION
    assert result["pages"][0]["pdf_page_number"] == 1
    assert "Press Release" in result["pages"][0]["selectable_text"]
    assert all(
        page["section_id"] == GAZETTE_SECTION and page["pdf_page_number"] == index
        for index, page in enumerate(result["pages"][1:], start=2)
    )
    assert "SCHEDULE" in result["pages"][26]["selectable_text"]
    for other_id in PRINCIPAL_DOCUMENT_IDS:
        if other_id == ADVERTISING_DOCUMENT_ID:
            continue
        other = _by_id(principal_extractions)[other_id]
        assert other["section_classification"] == "not_applicable"
        assert other["sections"] == []
        assert all(page["section_id"] is None for page in other["pages"])


def test_mojibake_is_not_relabelled():
    script, warnings = classify_span(
        "jftLVªh laö Mhö ,yö&33004@99",
        "Devnagari-ChanakyaNormal",
    )
    assert script == SCRIPT_ENCODING_PROBLEM
    assert "devanagari_font_decoded_as_latin" in warnings

    hindi_script, hindi_warnings = classify_span("असाधारण", "Arial Unicode MS")
    assert hindi_script == SCRIPT_HINDI
    assert hindi_warnings == []

    english_script, english_warnings = classify_span("EXTRAORDINARY", "Times-Bold")
    assert english_script == SCRIPT_ENGLISH
    assert english_warnings == []


def test_empty_and_low_text_pages_are_reported(tmp_path):
    pdf_path = tmp_path / "synthetic.pdf"
    document = fitz.open()
    document.new_page()
    short = document.new_page()
    short.insert_text((72, 72), "Hi")
    normal = document.new_page()
    normal.insert_text((72, 72), "A" * 80)
    document.save(pdf_path)
    document.close()

    result = extract_regulatory_pdf(
        pdf_path,
        document_id="synthetic-regulatory",
        source_url=None,
    )
    assert [page["pdf_page_number"] for page in result["pages"]] == [1, 2, 3]
    assert result["pages"][0]["extraction_status"] == "empty"
    assert result["pages"][1]["extraction_status"] == "extracted"
    assert "low_text" in result["pages"][1]["warnings"]
    assert result["pages"][2]["warnings"] == []
    assert result["summary"]["empty_pages"] == [1]
    assert result["summary"]["low_text_pages"] == [2]
    assert result["summary"]["extracted_pages"] == 2
    assert "legal_status" not in result
