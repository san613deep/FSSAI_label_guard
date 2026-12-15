from labelguard.analysis.citations import filter_provision_ids


def test_unknown_citation_is_removed():
    result = filter_provision_ids(["real-1", "fake-9"], {"real-1"})
    assert result.ids == ["real-1"]
    assert result.rejected == ["fake-9"]
    assert result.needs_verification
    assert "Verification required" in result.note


def test_only_unknown_citation_is_cleared():
    result = filter_provision_ids(["fake-9"], {"real-1"})
    assert result.ids == []
    assert "Verification required" in result.note
