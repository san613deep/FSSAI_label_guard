from labelguard.extraction.classify import is_artwork_line
from labelguard.extraction.merge import merge_regions
from labelguard.schemas import Region


def test_artwork_note_is_excluded_when_native_text_is_strong():
    native = [Region("ingredients", "Ingredients: sugar, water. " * 4)]
    vision = [Region("artwork", "Pantone 123 C\nRevision no 4", is_artwork=True, source="vision")]
    merged = merge_regions(
        native=native,
        ocr=[],
        vision=vision,
        native_artwork=["105 mm"],
        ocr_artwork=[],
        native_is_strong=True,
        page_number=1,
    )
    assert any(region.content_type == "ingredients" for region in merged.regions)
    assert all(not region.is_artwork for region in merged.regions)
    assert any("Pantone" in note for note in merged.artwork_notes)
    assert merged.conflicts == []


def test_weak_native_and_ocr_disagreement_is_flagged():
    native = [Region("ingredients", "Ingredients: sugar, milk powder, cocoa butter, vanilla.")]
    ocr = [Region("ingredients", "Batch number XK-19 manufactured March 2024 expiry unknown.")]
    merged = merge_regions(
        native=native,
        ocr=ocr,
        vision=[],
        native_artwork=[],
        ocr_artwork=[],
        native_is_strong=False,
        page_number=2,
    )
    assert merged.conflicts
    assert "sugar" not in merged.regions[0].text


def test_pantone_line_is_artwork():
    assert is_artwork_line("PANTONE (solid coated) : 125 C")
    assert not is_artwork_line("Ingredients: collagen peptide, flavour.")
