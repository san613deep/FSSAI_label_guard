"""Pipeline, schema adapter, and unreadable-PDF tests for Module 1."""

import fitz
import pytest

from shared.schemas import ComplianceReport, ExtractedLabel
from modules.label_extraction import LabelExtractionError, extract_label, to_extracted_label
from modules.label_extraction.refine_content import analyze_pdf
from tests.phase51_checks import FIXTURES, LABEL_CHECKS, checker_for


@pytest.mark.parametrize(
    ("filename", "checker_name"),
    LABEL_CHECKS,
    ids=[name.replace(".pdf", "") for name, _checker in LABEL_CHECKS],
)
def test_pipeline_keeps_phase51_results(filename, checker_name, tmp_path):
    pdf_path = FIXTURES / filename
    result = extract_label(pdf_path, output_dir=tmp_path)
    checker_for(checker_name)(result)
    assert list(tmp_path.glob("*.xlsx")) == []
    assert to_extracted_label(result).file_name == filename


@pytest.mark.parametrize(
    ("filename", "checker_name"),
    LABEL_CHECKS,
    ids=[name.replace(".pdf", "") for name, _checker in LABEL_CHECKS],
)
def test_schema_adapter_preserves_extracted_text(filename, checker_name):
    data = analyze_pdf(FIXTURES / filename)
    checker_for(checker_name)(data)
    label = to_extracted_label(data, label_id=f"label-{filename}", file_name=filename)
    assert isinstance(label, ExtractedLabel)
    assert not isinstance(label, ComplianceReport)
    assert label.file_name == filename

    ingredient = next(element for element in label.elements if element.element_type == "ingredients")
    assert ingredient.extracted_text == data["ingredients"][0]["text"]
    assert ingredient.panel_name == "primary"
    assert ingredient.source_page == data["ingredients"][0]["page_number"]

    nutrition = next(element for element in label.elements if element.element_type == "nutrition_table")
    table = data["nutrition_tables"][0]
    for row in table["rows"]:
        assert " | ".join(row) in nutrition.extracted_text
    assert nutrition.bounding_box is not None

    primary_lines = "\n".join(
        element.extracted_text
        for element in label.elements
        if element.panel_name == "primary" and element.element_type not in {"ingredients", "nutrition_table", "other_table"}
    )
    secondary_lines = "\n".join(
        element.extracted_text for element in label.elements if element.panel_name == "secondary"
    )
    assert primary_lines == "\n".join(
        item["text"]
        for item in data["primary_label_content"]
        if item.get("content_type") not in {"nutrition_table", "other_table"}
    )
    assert secondary_lines == "\n".join(item["text"] for item in data["secondary_content"])


def test_extract_label_can_be_imported_without_running_cli():
    import modules.label_extraction.pipeline as pipeline

    assert callable(pipeline.extract_label)
    assert pipeline.extract_label.__module__ == "modules.label_extraction.pipeline"


def test_missing_pdf(tmp_path):
    with pytest.raises(FileNotFoundError):
        extract_label(tmp_path / "missing-label.pdf")


def test_invalid_pdf(tmp_path):
    pdf_path = tmp_path / "broken.pdf"
    pdf_path.write_bytes(b"%PDF-1.4\nthis is not a readable pdf")
    with pytest.raises(LabelExtractionError, match="Could not read the PDF"):
        extract_label(pdf_path)


def test_non_pdf_file(tmp_path):
    path = tmp_path / "notes.txt"
    path.write_text("not a label", encoding="utf-8")
    with pytest.raises(LabelExtractionError, match="existing PDF"):
        extract_label(path)


def test_encrypted_pdf(tmp_path):
    pdf_path = tmp_path / "locked.pdf"
    document = fitz.open()
    page = document.new_page()
    page.insert_text((72, 72), "Secret label")
    document.save(
        pdf_path,
        encryption=fitz.PDF_ENCRYPT_AES_256,
        owner_pw="owner-secret",
        user_pw="user-secret",
    )
    document.close()
    with pytest.raises(LabelExtractionError, match="password-protected"):
        extract_label(pdf_path)
