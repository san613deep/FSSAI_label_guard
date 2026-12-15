from labelguard.analysis.sanitize import sanitize_suggestion


def test_invented_licence_number_is_removed():
    suggestion = "Print FSSAI licence 10012011000999 on the pack."
    cleaned = sanitize_suggestion(suggestion, "FSSAI logo")
    assert "10012011000999" not in cleaned
    assert "manufacturer to supply" in cleaned


def test_number_printed_on_the_label_is_kept():
    suggestion = "Keep the printed licence 10012011000910."
    cleaned = sanitize_suggestion(suggestion, "Lic. No. 10012011000910")
    assert "10012011000910" in cleaned
