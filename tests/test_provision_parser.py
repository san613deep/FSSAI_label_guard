"""Provision parser tests for the five extracted FSSAI documents."""

import json
from pathlib import Path

import pytest

from modules.regulatory_ingestion.extract_regulatory_pdf import PRINCIPAL_DOCUMENT_IDS, project_root
from modules.regulatory_ingestion.parse_provisions import parse_principal_documents


ROOT = project_root()
MANIFEST_PATH = ROOT / "data" / "document_manifest.json"
EXTRACTION_DIR = ROOT / "data" / "regulatory_processed" / "extracted_text"
MANIFEST_BYTES = MANIFEST_PATH.read_bytes()
EXTRACTION_BYTES = {
    document_id: (EXTRACTION_DIR / f"{document_id}.json").read_bytes()
    for document_id in PRINCIPAL_DOCUMENT_IDS
}


@pytest.fixture(scope="module")
def parsed_documents(tmp_path_factory):
    output_dir = tmp_path_factory.mktemp("provisions")
    return parse_principal_documents(MANIFEST_PATH, EXTRACTION_DIR, output_dir)


def _by_id(parsed_documents):
    return {result["document_id"]: result for result in parsed_documents}


def _extraction_lines(document_id):
    extraction = json.loads(EXTRACTION_BYTES[document_id].decode("utf-8"))
    lines = []
    for page in extraction["pages"]:
        for block in page["blocks"]:
            if block.get("block_type") == "image":
                lines.append((page["pdf_page_number"], block.get("reading_order"), None, ""))
                continue
            for line in block.get("lines", []):
                text = line.get("text") or ""
                if text.strip():
                    lines.append((
                        page["pdf_page_number"],
                        block.get("reading_order"),
                        line.get("reading_order"),
                        text,
                    ))
    return lines


def _provision_lines(result):
    lines = []
    for provision in result["provisions"]:
        for source in provision["source_lines"]:
            lines.append((
                source["pdf_page_number"],
                source["block_reading_order"],
                source["line_reading_order"],
                source["text"],
            ))
    return lines


def test_manifest_and_extractions_are_not_modified(parsed_documents):
    assert MANIFEST_PATH.read_bytes() == MANIFEST_BYTES
    for document_id, original in EXTRACTION_BYTES.items():
        assert (EXTRACTION_DIR / f"{document_id}.json").read_bytes() == original
    assert [result["document_id"] for result in parsed_documents] == list(PRINCIPAL_DOCUMENT_IDS)


@pytest.mark.parametrize("document_id", PRINCIPAL_DOCUMENT_IDS)
def test_provenance_pages_and_exact_lines(parsed_documents, document_id):
    manifest = json.loads(MANIFEST_BYTES.decode("utf-8"))
    record = next(item for item in manifest["documents"] if item["document_id"] == document_id)
    result = _by_id(parsed_documents)[document_id]
    extraction = json.loads(EXTRACTION_BYTES[document_id].decode("utf-8"))

    assert result["legal_verification"] == "not_verified"
    assert result["parent_document_id"] == record["parent_document_id"]
    assert result["document_type"] == record["document_type"]
    assert result["source_url"] == extraction["source_url"]
    assert result["source_checksum_sha256"] == extraction["checksum_sha256"]
    assert result["original_filename"] == extraction["original_filename"]
    assert "publication_date" not in result
    assert "legal_status" not in result

    assert set(_provision_lines(result)) == set(_extraction_lines(document_id))
    page_count = extraction["page_count"]
    for provision in result["provisions"]:
        assert provision["document_id"] == document_id
        assert provision["legal_verification"] == "not_verified"
        assert provision["parsing_method"]
        assert provision["parsing_status"] in {"parsed", "unclassified", "not_verified_evidence"}
        assert provision["pdf_page_start"] <= provision["pdf_page_end"]
        for source in provision["source_lines"]:
            assert 1 <= source["pdf_page_number"] <= page_count
            assert source["pdf_page_number"] >= provision["pdf_page_start"]
            assert source["pdf_page_number"] <= provision["pdf_page_end"]
            if source["text"]:
                assert len(source["bbox"]) == 4
        if provision["printed_number"] is not None:
            assert provision["printed_number"] in provision["text"]
        if provision["term"] is not None:
            assert provision["term"] in provision["text"]

    output = json.loads(Path(result["output_path"]).read_text(encoding="utf-8"))
    assert output["summary"]["provision_count"] == len(result["provisions"])


def test_act_chapters_nested_clauses_and_definitions(parsed_documents):
    result = _by_id(parsed_documents)["fssai-act-original"]
    chapters = [item for item in result["provisions"] if item["provision_type"] == "chapter"]
    assert [item["printed_number"] for item in chapters] == [
        "I", "II", "III", "IV", "V", "VI", "VII", "VIII", "IX", "X", "XI", "XII",
    ]
    schedules = [item for item in result["provisions"] if item["provision_type"] == "schedule"]
    assert [item["printed_number"] for item in schedules] == ["FIRST", "SECOND"]

    section_three = next(
        item for item in result["provisions"]
        if item["provision_type"] == "section"
        and item["printed_number"] == "3"
        and "Definitions" in item["text"]
    )
    definition = next(
        item for item in result["provisions"]
        if item["provision_type"] == "definition" and item["term"] == "adulterant"
    )
    assert "“adulterant” means any material which is or could be employed for making the" in definition["text"]
    assert definition["parent_provision_id"] is not None
    parent_ids = []
    by_provision = {item["provision_id"]: item for item in result["provisions"]}
    cursor = definition
    while cursor["parent_provision_id"]:
        cursor = by_provision[cursor["parent_provision_id"]]
        parent_ids.append(cursor["provision_id"])
    assert section_three["provision_id"] in parent_ids

    section_one = next(
        item for item in result["provisions"]
        if item["provision_type"] == "section" and item["printed_number"] == "1"
    )
    clause = next(
        item for item in result["provisions"]
        if item["parent_provision_id"] == section_one["provision_id"] and item["printed_number"] == "1"
    )
    assert clause["provision_type"] == "clause"
    assert "(1)" in clause["text"]
    assert "This Act may be called the Food Safety and Standards Act, 2006." in clause["text"]


def test_multi_page_table_schedules_and_clauses(parsed_documents):
    packaging = _by_id(parsed_documents)["fssai-packaging-original"]
    table = next(
        item for item in packaging["provisions"]
        if item["provision_type"] == "table" and item["printed_number"] == "1"
    )
    table_pages = {line["pdf_page_number"] for line in table["source_lines"]}
    assert 14 in table_pages and 15 in table_pages
    barium_row = next(
        row for row in table["rows"]
        if any("Barium" in text for cell in row["cells"] for text in cell["source_texts"])
    )
    assert barium_row["pdf_page_number"] == 14
    cell_texts = [text for cell in barium_row["cells"] for text in cell["source_texts"]]
    assert any("Barium" in text for text in cell_texts)
    assert any(text.strip() == "1.0" for text in cell_texts)
    assert len(barium_row["cells"]) >= 2

    schedules = [item["printed_number"] for item in packaging["provisions"] if item["provision_type"] == "schedule"]
    assert schedules == ["I", "II", "III", "IV"]
    short_title = next(
        item for item in packaging["provisions"]
        if item["provision_type"] == "regulation" and item["printed_number"] == "1"
    )
    embedded = next(
        item for item in packaging["provisions"]
        if item["parent_provision_id"] == short_title["provision_id"] and item["printed_number"] == "1"
    )
    assert embedded["text"].startswith("(1)")
    first_piece = embedded["text"].split("\n", 1)[0]
    assert first_piece in short_title["source_lines"][0]["text"]
    assert "Regulations, 2018." in embedded["text"]

    spanning = [
        item for item in packaging["provisions"]
        if item["pdf_page_start"] != item["pdf_page_end"]
    ]
    assert spanning


def test_press_release_schedules_and_unclassified_text(parsed_documents):
    advertising = _by_id(parsed_documents)["fssai-advertising-claims-original"]
    press = [item for item in advertising["provisions"] if item["provision_type"] == "press_release"]
    assert len(press) == 1
    assert press[0]["pdf_page_start"] == 1
    assert press[0]["pdf_page_end"] == 1
    assert "Press Release" in press[0]["text"]
    assert "Food Safety and Standards (Advertising and Claims) Regulations, 2018" in press[0]["text"]
    assert all(
        item["pdf_page_start"] > 1
        for item in advertising["provisions"]
        if item["provision_type"] in {"regulation", "schedule", "clause"}
    )
    schedule_numbers = [
        item["printed_number"]
        for item in advertising["provisions"]
        if item["provision_type"] == "schedule"
    ]
    assert schedule_numbers == ["I", "II", "III", "IV", "V"]
    tables = [item for item in advertising["provisions"] if item["provision_type"] == "table"]
    assert tables
    assert any(len(row["cells"]) >= 2 for table in tables for row in table["rows"])

    supplements = _by_id(parsed_documents)["fssai-health-supplements-original"]
    encoding = [
        item for item in supplements["provisions"]
        if "encoding_problem_not_verified_evidence" in item["warnings"]
    ]
    assert encoding
    assert all(item["parsing_status"] == "not_verified_evidence" for item in encoding)
    assert all(item["confidence"] is None for item in encoding)
    assert all(item["provision_type"] == "unclassified" for item in encoding)
    assert supplements["summary"]["unclassified_text_count"] > 0
    assert "jftLVªh laö Mhö ,yö&33004@99" in "".join(item["text"] for item in encoding)
    schedule_numbers = [
        item["printed_number"]
        for item in supplements["provisions"]
        if item["provision_type"] == "schedule"
    ]
    assert "I" in schedule_numbers

    labelling = _by_id(parsed_documents)["fssai-labelling-display-original"]
    assert [item["printed_number"] for item in labelling["provisions"] if item["provision_type"] == "chapter"] == [
        "1", "2", "3", "4", "5",
    ]
    act_term = next(
        item for item in labelling["provisions"]
        if item["provision_type"] == "definition" and item["term"] == "Act"
    )
    assert "Food Safety and Standards Act, 2006" in act_term["text"]
    assert labelling["summary"]["unclassified_text_count"] > 0
    assert advertising["summary"]["unclassified_text_count"] > 0
    assert packaging_has_unclassified(parsed_documents)


def packaging_has_unclassified(parsed_documents) -> bool:
    packaging = _by_id(parsed_documents)["fssai-packaging-original"]
    return packaging["summary"]["unclassified_text_count"] > 0
