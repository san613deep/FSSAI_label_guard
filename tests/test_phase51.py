"""Phase 5.1 regression tests for the four original sample labels."""

import pytest

from tests.phase51_checks import (
    FIXTURES,
    LABEL_CHECKS,
    _assert_words_retained,
    check_workbook,
    checker_for,
)
from modules.label_extraction.refine_content import analyze_pdf


@pytest.mark.parametrize(
    ("filename", "checker_name"),
    LABEL_CHECKS,
    ids=[name.replace(".pdf", "") for name, _checker in LABEL_CHECKS],
)
def test_phase51_label(filename, checker_name, tmp_path):
    pdf_path = FIXTURES / filename
    assert pdf_path.is_file(), pdf_path
    data = analyze_pdf(pdf_path)
    checker_for(checker_name)(data)
    _assert_words_retained(pdf_path, data)
    check_workbook(data, pdf_path, tmp_path)
