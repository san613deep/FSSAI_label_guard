"""User-facing result language stays separate from a legal verdict."""

from modules.review_app.results import NOTICE, ReviewResult, review_headlines


def test_zero_findings_use_the_required_headlines_and_notice():
    headlines = review_headlines(
        applicability="unknown",
        review_flag_count=1,
        warnings=["product_name: The name is a candidate and was not confirmed."],
        review_required=True,
        finding_count=0,
    )
    assert headlines == [
        "Assessment completed",
        "Insufficient information",
        "Review required",
        "No enforceable finding produced",
    ]
    assert NOTICE == "A finding count of zero is not a legal compliance verdict."
    assert "compliant" not in ReviewResult.model_fields


def test_known_category_without_warnings_omits_insufficient_information():
    headlines = review_headlines(
        applicability="in_scope",
        review_flag_count=0,
        warnings=[],
        review_required=False,
        finding_count=2,
    )
    assert headlines == ["Assessment completed"]


def test_review_required_stays_between_insufficient_information_and_zero_findings():
    headlines = review_headlines(
        applicability="in_scope",
        review_flag_count=0,
        warnings=[],
        review_required=True,
        finding_count=0,
    )
    assert headlines == [
        "Assessment completed",
        "Review required",
        "No enforceable finding produced",
    ]
