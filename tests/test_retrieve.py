from labelguard.knowledge.retrieve import retrieve
from labelguard.schemas import Provision


def _provision(provision_id, categories, topics, text="licence number on the label"):
    return Provision(
        id=provision_id,
        regulation_name="Example Regulations",
        provision_ref="4. Example",
        text=text,
        source_file="example.pdf",
        page=1,
        categories=categories,
        topics=topics,
        role="operative",
    )


def test_category_specific_provision_is_not_used_for_a_general_food():
    provisions = [
        _provision("specific", ["health_supplement"], ["licence"], "FSSAI licence for a health supplement"),
        _provision("general", ["all"], ["licence"], "FSSAI licence number for every package"),
    ]
    found = retrieve(provisions, category="general_packaged_food", topics=["licence"], query="FSSAI licence number")
    assert [item.id for item in found] == ["general"]


def test_noisy_heading_ranks_below_a_readable_provision():
    noisy = _provision(
        "noisy",
        ["all"],
        ["mrp"],
        "retail sale price is mentioned in a garbled schedule of package sizes",
    )
    noisy.provision_ref = "2. Be Tey I"
    clean = _provision(
        "clean",
        ["all"],
        ["mrp"],
        "Every package shall bear the maximum retail price inclusive of all taxes.",
    )
    clean.provision_ref = "6. Declarations to be made on every package"
    found = retrieve(
        [noisy, clean],
        category="health_supplement",
        topics=["mrp"],
        query="maximum retail price inclusive of all taxes",
    )
    assert found[0].id == "clean"


def test_all_category_provision_applies_to_a_supplement():
    provisions = [_provision("general", ["all"], ["ingredients"], "list of ingredients on the label")]
    found = retrieve(provisions, category="health_supplement", topics=["ingredients"], query="ingredients")
    assert [item.id for item in found] == ["general"]
