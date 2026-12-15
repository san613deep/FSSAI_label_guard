from labelguard.analysis.category import detect_category
from labelguard.schemas import ExtractedLabel, Region


def test_named_health_supplement_is_confident():
    label = ExtractedLabel(regions=[Region("general", "Food category: Health Supplement")])
    proposal = detect_category(label)
    assert proposal.category == "health_supplement"
    assert proposal.confidence >= 0.6


def test_a_stated_food_category_code_can_continue():
    label = ExtractedLabel(
        regions=[Region("general", "Food Category 99.1 Natural Sweetener Each uncoated tablet contains")]
    )
    proposal = detect_category(label)
    assert proposal.category == "general_packaged_food"
    assert proposal.confidence >= 0.6


def test_unnamed_capsule_needs_confirmation():
    label = ExtractedLabel(regions=[Region("general", "Vitamin C capsules")])
    proposal = detect_category(label)
    assert proposal.category == "health_supplement"
    assert proposal.confidence < 0.6
