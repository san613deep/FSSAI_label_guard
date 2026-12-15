# Sample Labels and Expected Label Understanding

I will provide three sample label PDFs to help demonstrate the type of documents the system will need to process.

These sample files should be used by the developer to understand the practical challenges of label extraction and analysis.

## Important: Labels Are Complex Artwork, Not Simple Documents

The uploaded labels may contain multiple sections, panels, columns, tables, graphical elements, and text blocks.

The information on a label may be placed in different locations and may not follow a simple reading order from top to bottom.

For example, a single label can contain:

- Product name and product description.
- Ingredients.
- Nutritional information tables.
- Health or marketing claims.
- Warnings and caution statements.
- Recommended usage information.
- Manufacturer and marketer details.
- Addresses.
- FSSAI licence numbers.
- Net quantity.
- Batch number, manufacturing date, expiry date, and MRP fields.
- Customer care information.
- Storage instructions.
- Symbols, logos, and decorative graphics.

Some labels may also be **carton or packaging artwork** containing multiple sides or panels of the same package.

Therefore, the system must not treat the entire PDF as one continuous block of text.

## Expected Extraction Approach

The developer should design the extraction process so that it attempts to understand both the **content and the layout** of the label.

The system should, where possible:

### 1. Identify Different Label Regions

The system should identify separate areas such as:

- Front panel.
- Back panel.
- Side panels.
- Nutrition table.
- Ingredients section.
- Claims section.
- Manufacturer details.
- Pricing and batch information.

### 2. Preserve the Relationship Between Text and Its Location

Extracted text should retain information about its approximate location or region on the original label wherever possible.

This is important because the position and surrounding content can help determine what a piece of text represents.

For example, a number appearing inside a nutrition table should not be treated in the same way as a number appearing next to an MRP or an FSSAI licence number.

### 3. Classify Extracted Content

After extraction, the system should organise content into meaningful categories before performing regulatory analysis.

For example:

| Content Found | Possible Classification |
|---|---|
| List of food substances and additives | Ingredients |
| Rows and columns containing nutrient values | Nutrition Information |
| Promotional or health-related statements | Claims |
| Company name and location | Manufacturer/Marketer Address |
| FSSAI number | Licence Number |
| Product lot details | Batch Information |
| Price field | MRP |
| Quantity statement | Net Quantity |
| Caution statements | Warning/Caution |
| Instructions for consumption | Recommended Usage |

The system should use **text content, surrounding context, layout, headings, and position** to classify information.

## Handling Extraction Errors

The developer should be aware that PDF text extraction and OCR can produce unreliable results.

Possible problems include:

- Text from different columns being mixed together.
- Incorrect reading order.
- Table values being extracted in the wrong sequence.
- OCR recognizing text that is not actually present.
- Decorative elements or graphics being incorrectly identified as text.
- Characters and numbers being incorrectly recognized.

Therefore, the system should not blindly trust either direct PDF extraction or OCR.

Where possible, the system should:

1. Inspect the original PDF structure.
2. Extract native text when reliable.
3. Use OCR only when necessary.
4. Compare and validate extraction results where appropriate.
5. Preserve layout and location information.
6. Flag uncertain or conflicting text for review.

## Important Separation: Product Label vs Artwork Information

Some artwork files may contain information that is **not part of the actual consumer-facing product label**, such as:

- Artwork approval sheets.
- Design dimensions.
- Colour references.
- Revision numbers.
- Internal remarks.
- Approval signatures or workflow information.

The system should attempt to distinguish such artwork or internal production information from the actual product label content.

This information should not automatically be analysed as part of the product's regulatory declarations.

## Main Requirement

Before starting compliance analysis, the system should first answer:

**What information is present on this label, where is it located, and what type of information is it?**

The recommended workflow is:

**Inspect PDF → Extract Text → Preserve Layout → Identify Label Regions → Classify Content → Validate Extraction → Analyse Against Regulations**

