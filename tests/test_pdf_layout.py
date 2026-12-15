from labelguard.extraction.layout import layout_regions
from labelguard.extraction.pdf_inspect import inspect_pdf
from tests.pdf_fixture import write_simple_pdf

STREAM = b"""BT
/F1 12 Tf
20 180 Td
(Ingredients) Tj
0 -18 Td
(Sugar) Tj
ET
BT
/F1 12 Tf
250 180 Td
(MRP) Tj
0 -18 Td
(Rs 100) Tj
ET
"""


def test_pdf_text_keeps_columns_apart(tmp_path):
    path = tmp_path / "columns.pdf"
    write_simple_pdf(path, STREAM)
    pages = inspect_pdf(path)
    assert pages[0].blocks
    regions, _artwork = layout_regions(pages[0].blocks, pages[0].width, page_number=1, source="native")
    ingredients = " ".join(region.text for region in regions if region.content_type == "ingredients")
    prices = " ".join(region.text for region in regions if region.content_type == "mrp")
    assert "Sugar" in ingredients
    assert "100" not in ingredients
    assert "MRP" in prices or any("MRP" in region.text for region in regions)
    assert not any("MRP" in region.text and "Sugar" in region.text for region in regions)
