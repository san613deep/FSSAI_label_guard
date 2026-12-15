from labelguard.extraction.columns import cluster_columns
from labelguard.schemas import Block


def test_two_columns_are_not_mixed():
    blocks = [
        Block("Ingredients", 10, 10, 90, 22),
        Block("Sugar", 10, 30, 50, 42),
        Block("MRP", 300, 10, 340, 22),
        Block("Rs. 100", 300, 30, 370, 42),
    ]
    columns = cluster_columns(blocks, page_width=400)
    assert len(columns) == 2
    left = " ".join(columns[0].lines)
    right = " ".join(columns[1].lines)
    assert "Sugar" in left
    assert "100" not in left
    assert "MRP" in right
    assert "Ingredients" not in right
