"""Original Phase 5.1 checks for the four sample labels.

Expected ingredient text, nutrition headers, and cell values are unchanged
from Smart PDF Box Extractor test_phase51.py.
"""

from pathlib import Path

import fitz
from openpyxl import load_workbook

from modules.label_extraction.refine_content import load_page_items


FIXTURES = Path(__file__).resolve().parent / "fixtures" / "labels"

LABEL_CHECKS = (
    ("Vestige Prime Sea Buckthorn.pdf", "check_sea_buckthorn"),
    ("Krill Oil.pdf", "check_krill"),
    ("Fibre  New Jar.pdf", "check_fibre"),
    ("Hair_Skin & Nail.pdf", "check_hair"),
)


def _assert_separated(table, left, right):
    for row in table["rows"]:
        for cell in row:
            if left in cell and right in cell:
                raise AssertionError(f"{left!r} and {right!r} were merged in one cell: {cell!r}")


def _assert_words_retained(pdf_path, data):
    document = fitz.open(pdf_path)
    transcript = "\n".join(item["text"] for item in data["all_extracted_text"])
    missing = []
    for page in document:
        _lines, words = load_page_items(page)
        for word in words:
            if word["text"] not in transcript:
                missing.append(word["text"])
    document.close()
    if missing:
        raise AssertionError(f"{pdf_path.name} dropped words: {missing[:8]}")


def check_sea_buckthorn(data):
    ingredient = data["ingredients"][0]["text"]
    expected = (
        "Ingredients: Sea Buckthorn Extract, Emulsifier (INS 460(i)), Magnesium Stearate, "
        "Anti-caking Agent (INS 551 & 553(iii)), Preservative (INS 211), "
        "Hydroxypropyl Methyl Cellulose (Veg. capsule), Capsule Colours (INS 133 & 171)"
    )
    if ingredient != expected:
        raise AssertionError(ingredient)
    if "NOT FOR MEDICINAL" in ingredient or "taxes" in ingredient.lower():
        raise AssertionError("Ingredients picked up neighbouring label text")
    table = data["nutrition_tables"][0]
    if table["column_count"] != 4:
        raise AssertionError(table["column_count"])
    header = table["rows"][0]
    if header != ["Nutrients", "Per 100 g", "Per Serving", "*% RDA Per Serving"]:
        raise AssertionError(header)
    energy = next(row for row in table["rows"] if row[0].startswith("Energy"))
    if energy[1:] != ["363.63 kcal", "2.00 kcal", "0.10%"]:
        raise AssertionError(energy)
    _assert_separated(table, "363.63", "2.00")
    _assert_separated(table, "90.90", "500")
    if len([row for row in table["rows"] if row[0] and row[0] != "Nutrients"]) != 12:
        raise AssertionError("A nutrition row is missing")
    secondary = "\n".join(item["text"] for item in data["secondary_content"])
    primary = "\n".join(item["text"] for item in data["primary_label_content"])
    if "PANTONE" not in secondary:
        raise AssertionError("Colour references were not kept as secondary content")
    if "PANTONE" in primary:
        raise AssertionError("Colour references were mixed into the primary label")
    if "Ingredients:" not in primary or "363.63 kcal" not in primary:
        raise AssertionError("Primary label is missing ingredients or nutrition values")


def check_krill(data):
    ingredient = data["ingredients"][0]["text"]
    if not ingredient.endswith("Purified water."):
        raise AssertionError(ingredient)
    if "pregnant" in ingredient.lower() or "MSO" in ingredient:
        raise AssertionError(ingredient)
    if "Gelatin - Food Grade (INS 428)" not in ingredient:
        raise AssertionError(ingredient)
    table = data["nutrition_tables"][0]
    energy = next(row for row in table["rows"] if row[0].startswith("Energy"))
    if energy != ["Energy^", "428 kcal", "3.21 kcal", "0.16%"]:
        raise AssertionError(energy)
    astaxanthin = next(row for row in table["rows"] if row[0].startswith("Astaxanthin"))
    if astaxanthin[2] != "Traces":
        raise AssertionError(astaxanthin)
    _assert_separated(table, "428", "3.21")


def check_fibre(data):
    ingredient = data["ingredients"][0]["text"]
    if ingredient != "Ingredients: Inulin, Partially Hydrolysed Guar Gum, Resistant Maltodextrin.":
        raise AssertionError(ingredient)
    if "active ingredients" in ingredient.lower():
        raise AssertionError(ingredient)
    flagged = [item for item in data["review"] if "active ingredients" in item["detail"]]
    if not flagged:
        raise AssertionError("The extra composition sentence was omitted without a review flag")
    table = data["nutrition_tables"][0]
    if table["column_count"] != 5:
        raise AssertionError(table["column_count"])
    energy = next(row for row in table["rows"] if row[0].startswith("Energy"))
    if energy != ["Energy^", "203.02 kcal", "12.18 kcal", "**", "0.61%"]:
        raise AssertionError(energy)
    sodium = next(row for row in table["rows"] if "Sodium" in row[0])
    if sodium[0] != "Sodium":
        raise AssertionError(sodium)
    _assert_separated(table, "203.02", "12.18")
    _assert_separated(table, "0.61%", "12.18")


def check_hair(data):
    ingredient = data["ingredients"][0]["text"]
    if "Preservative (INS 218)" not in ingredient:
        raise AssertionError(ingredient)
    if "60 Capsules" in ingredient or "NOT FOR" in ingredient:
        raise AssertionError(ingredient)
    table = data["nutrition_tables"][0]
    energy = next(row for row in table["rows"] if row[0].startswith("Energy"))
    if energy != ["Energy^", "1164.67 kcal", "3.89 kcal", "0.19"]:
        raise AssertionError(energy)
    biotin = next(row for row in table["rows"] if "Biotin" in row[0])
    if biotin[1:] != ["3.59 mg", "12 mcg", "30"]:
        raise AssertionError(biotin)
    _assert_separated(table, "1164.67", "3.89")


def check_workbook(data, pdf_path, output_dir):
    output_dir.mkdir(exist_ok=True)
    excel_path = output_dir / f"{pdf_path.stem}_phase51.xlsx"
    from modules.label_extraction.refine_content import export_workbook
    export_workbook({**data, "source_file": pdf_path.name}, excel_path)
    workbook = load_workbook(excel_path)
    expected = [
        "Primary Label Content",
        "Ingredients",
        "Nutrition Tables",
        "Other Tables",
        "Secondary Content",
        "All Extracted Text",
        "Extraction Review",
    ]
    if workbook.sheetnames != expected:
        raise AssertionError(workbook.sheetnames)
    ingredients = workbook["Ingredients"]
    declaration = ingredients.cell(2, 4).value or ""
    if data["ingredients"][0]["text"] not in declaration:
        raise AssertionError("Workbook ingredients cell does not contain the full declaration")
    nutrition = workbook["Nutrition Tables"]
    found = False
    for row in nutrition.iter_rows(min_row=2, values_only=True):
        cells = ["" if value is None else str(value) for value in row]
        if any(cell.startswith("Energy") for cell in cells):
            found = True
            quantity_cells = [cell for cell in cells if "kcal" in cell]
            if len(quantity_cells) < 2:
                raise AssertionError(f"Energy quantities are not in separate cells: {cells}")
            break
    if not found:
        raise AssertionError("Energy row missing from the workbook")


def checker_for(name):
    return globals()[name]
