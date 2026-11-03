# Regulatory Provision Parser Quality Audit

This audit reviews the five parsed provision files in `data/regulatory_processed/provisions/` against the extracted-text files in `data/regulatory_processed/extracted_text/`. It does not change the parser, the JSON, or the tests.

Parsing status is not a legal verification. Nothing in this report is a finding that a provision is in force, amended, or repealed.

The unit for unclassified content is the source line. One unclassified provision often holds many lines. Line totals match the parsed summaries: 84, 6,314, 1,088, 815, and 1,121.

Every non-empty extracted line appears in the parsed source lines, and the parsed files add none. PDF page numbers on those lines are the 1-based page indexes from extraction. That check passed for all five documents (0 missing lines, 0 extra lines).

## Unclassified lines by category

| Category | Act | Health supplements | Labelling | Packaging | Advertising | Total |
|---|---:|---:|---:|---:|---:|---:|
| Valid regulatory text not recognized | 15 | 0 | 0 | 0 | 0 | 15 |
| Continuation of an existing provision | 0 | 0 | 0 | 0 | 0 | 0 |
| Table or schedule content | 0 | 11 | 18 | 17 | 12 | 58 |
| Hindi or encoding-affected text | 0 | 4,810 | 908 | 717 | 969 | 7,404 |
| Running headers, footers, page numbers, and gazette datelines | 69 | 1,183 | 121 | 45 | 79 | 1,497 |
| Press releases or other non-regulatory text | 0 | 0 | 0 | 0 | 0 | 0 |
| Genuinely ambiguous content | 0 | 310 | 41 | 36 | 61 | 448 |
| **Unclassified lines** | **84** | **6,314** | **1,088** | **815** | **1,121** | **9,422** |

Corresponding unclassified provisions, using the category of most of the provision's lines:

| Category | Act | Health supplements | Labelling | Packaging | Advertising |
|---|---:|---:|---:|---:|---:|
| Valid regulatory text not recognized | 1 | 0 | 0 | 0 | 0 |
| Table or schedule content | 0 | 11 | 18 | 12 | 5 |
| Hindi or encoding-affected text | 0 | 1,583 | 207 | 286 | 453 |
| Running headers, footers, and page numbers | 69 | 988 | 72 | 24 | 46 |
| Genuinely ambiguous content | 0 | 227 | 34 | 13 | 16 |
| **Unclassified provisions** | **70** | **2,809** | **331** | **335** | **520** |

The Health Supplements file accounts for 6,314 of 9,422 unclassified lines. Of those, 4,810 are Hindi or Latin text produced from a non-Unicode font, and 1,183 are repeated gazette furniture. The English regulations and schedules were largely parsed. The damage in that file is misclassification of tables that were not left unclassified.

No unclassified line is the Advertising press release. That text is a separate `press_release` provision on PDF page 1.

## Category examples

### Valid regulatory text not recognized

The Act's enacting preamble is one unclassified provision, `fssai-act-original:0001`, PDF page 1. It is real front matter, and it has no chapter or section number to attach to. Fifteen lines, including:

- `MINISTRY OF LAW AND JUSTICE`
- `The following Act of Parliament received the assent of the President on 23rd August,`
- `FOOD SAFETY AND STANDARDS ACT, 2006`
- `No. 34 OF 2006`
- `BE it enacted by Parliament in the Fifty-seventh Year of the Republic of India as`

Sections 1 through 101 were still recognized after this block.

### Continuation text

Unclassified continuation lines: none. Once a provision is open, a following English line that is not a new marker is appended to it. The failure is the opposite of a dropped continuation: the open provision also absorbs text that is not a continuation. See the multi-page section below.

### Table or schedule content left unclassified

Bare serials were left unclassified when they had no header row on the same baseline.

Health Supplements, PDF page 19, `fssai-health-supplements-original:0635`:

`1.`

Labelling, PDF page 5, `fssai-labelling-display-original:0032`:

`1.`

These are markers without their row text. The row text is often on a neighbouring encoding-affected line, so the serial alone does not establish a column.

### Hindi or encoding-affected text

Health Supplements, PDF page 1, `fssai-health-supplements-original:0001`:

`jftLVªh laö Mhö ,yö&33004@99`

This is the Gazette masthead from a Devanagari font that PyMuPDF returned as Latin. It is stored, it is not repaired, and it is not treated as verified wording.

Labelling, PDF page 18, Hindi body kept unclassified:

`10. गैर-खुिरा पात्र की लेबललंग अपेक्षाएं`

Packaging and Advertising also contain Devanagari lines that still begin with an ASCII number. Those were not left unclassified. They were opened as regulations. See weaknesses below.

### Running headers, footers, page numbers, and datelines

Act, PDF page 2, `fssai-act-original:0021`:

`2`

Health Supplements, PDF page 1, `fssai-health-supplements-original:0002` and `:0004`:

`REGD. NO. D. L.-33004/99`

`EXTRAORDINARY`

Health Supplements, PDF page 1, `fssai-health-supplements-original:0010`:

`NEW DELHI, MONDAY, DECEMBER 26, 2016/ PAUSA 5, 1938`

The same dateline pattern appears once in Labelling (page 1), Packaging (page 1), and Advertising (page 2).

### Press releases and other non-regulatory text

None of the unclassified lines are press-release text. Advertising PDF page 1 is parsed as `press_release` and includes `Press Release` and `Food Safety and Standards (Advertising and Claims) Regulations, 2018`. Its page range is 1–1.

### Genuinely ambiguous content

Health Supplements, PDF page 16:

`1-`

`(i)`

`(ii)`

`(iii)`

The marker is visible and the sentence is not on that line. Assigning these to a parent clause would invent a relationship. Labelling also has 21 image blocks with empty selectable text; those sit in this category because no wording was extracted.

## Missed or misread provisions

The Act is the clean control. Chapters I–XII, sections 1–101 in order, and the First and Second Schedules are present. Section parents are the chapters.

Health Supplements English headings that were parsed, without inventing numbers the source line does not print:

- PDF page 72: `Short title and commencement. - (1) These regulations may be called the Food Safety and Standards (Health` (no printed number)
- PDF page 73: `2. Definitions.- In these regulations, unless the context otherwise requires,-`
- PDF page 73: `3. General requirements.- (1) The articles of food sold in capsule format...`
- Later unnumbered headings: `Claims.`, `Health supplements.`, `Nutraceuticals.`, `Food for special medical purpose.`, `Food with added probiotic ingredients.`, `Food with added prebiotic ingredients.`, `Specialty food containing plant or botanical ingredients...`, `Novel food.`

Schedules I, II, III, IV, VA, VB, VC, VD, VE, VF, VI, VII, and VIII were recognized.

What was misread as a regulation, on PDF pages 52–72, is an additive-code table. Examples:

- Page 52: `2. 304, 305 3. 951 4. 962 5. 901`
- Page 53: `19. 385, 386 20. 143 21. 163(ii) 22. 132`
- Pages 66–72, false regulation `24`: the provision continues through the English enacting formula and ends `...hereby makes the following regulations, namely:- Regulations 1.`

Those printed numbers are on the page, but they are table indexes and INS-style codes, not regulation numbers of this instrument.

Labelling English regulations that were parsed include the unnumbered short title on page 27 and numbered regulations 2–6 and 7–13. Between them, measurement rows were also parsed as regulations:

- PDF page 11: `1. 3 2.5 6`
- PDF page 37: `1. 1 2 Above 100 cm2 upto 500 cm2`

Packaging English regulations 1–5 on pages 12–15 are present. A separate provision also uses printed number 5 for Hindi text on pages 5–11:

`5. सांकेितक पैके!जंग सामDी क* एक सूची...`

Advertising English text includes regulations 1–10, 12, and 14, plus an unnumbered `Redressal of non-compliance.- (1)`. Hindi lines on pages 9–11 were also stored as regulations 8, 11, 12, and 14. This audit does not treat the absence of an English printed number 11 or 13 as proof that the Gazette has no such regulation.

No standalone `PART` or `ANNEXURE` heading was found in these five files. Gazette running text such as `PART III—Section 4` was correctly kept out of the part hierarchy.

Definitions are incomplete as a type. A lettered item becomes a definition only when the opening line contains `means`. In the Act, section 3 has 25 definition provisions and 27 sub-clauses. One sub-clause continues into the next term:

`(iii) is not conspicuously or correctly stated on the outside thereof within the limits of variability laid down under this Act. (zg) “notification” means a not`

The term is in the source text. The boundary was missed.

## Hierarchy

There are no dangling `parent_provision_id` values.

Sound relationships:

- Act sections belong to chapters I–XII.
- Act definitions of the form `(a) “adulterant” means...` belong to clause `(1)` under section 3.
- Labelling regulations 2–13 that are real headings belong to chapters 1–5.
- Schedule notes and lettered items in the Health Supplements schedules are children of those schedules, except the items noted below.

Unsound relationships:

- Health Supplements code-table rows are root regulations, the same level as regulation 2 (`Definitions`).
- Schedule VII's `Note.- (1) These organisms may be used either singly or in combination...` was typed as a regulation under that schedule. The source calls it a note.
- Labelling's area table rows are children of chapter 2, between regulation 6 and regulation 7.
- Advertising regulation 2's text includes a page header: `2. Definitions – (1) In these regulations unless the context otherwise requires,- ¹Hkkx IIIµ[k.M 4º`

## Exact text and page references

Source line text and bounding boxes were copied from extraction. The comparison of `(page, block order, line order, text)` is equal for all five documents. Each source line's PDF page number lies inside that provision's `pdf_page_start`–`pdf_page_end`.

Preservation is not verification. Encoding-affected text is preserved in its broken form on purpose.

## Multi-page provisions

Some joins follow the English text onto the next page. Act section 88 covers PDF pages 59–60. Packaging Table 1 covers pages 14–15 and still has separate cells for `Barium` and `1.0` on page 14.

Other joins cross material that is not the same provision:

- Health Supplements false regulation 24 runs from page 66 through page 72 and includes the English words that introduce the regulations.
- Packaging's Hindi provision numbered 5 runs from page 5 through page 11, then the English regulation 1 starts on page 12.
- An open provision stays open while a whole page is sent to unclassified Hindi. Labelling clause `(4)` records pages 17 and 19 and not page 18. Page 18 is a different Hindi block, beginning `अध् याय-4` and `10. गैर-खुिरा पात्र की लेबललंग अपेक्षाएं`, plus the running header `THE GAZETTE OF INDIA : EXTRAORDINARY`. The clause text itself also contains the header fragment `[भागIII—खण् ड 4]`.

## Table alignment

Health Supplements produced no `table` provisions. Schedule IV, PDF pages 90–113, holds 2,230 source lines inside the schedule. The header is one field per line, so it never formed a header row:

`S. No.`

`Botanical name and part used`

`Common name`

`Permitted range of usage for adults per day (given in terms of raw herb/ material)`

The first record is also one field per line: `Abelmoschus esculentus (L.) Moench.`, `Fruit/Root`, `Bhindi`, `5-10 g (as powder)`. The words are preserved. The columns are not.

Where a header row was detected, column counts still drift:

| Document | Pages | Header cells | Data-row width | What goes wrong |
|---|---|---:|---|---|
| Labelling declaration table | 42–46 | 3 (`SI. No.`, `Ingredients/additives`, `Declarations`) | 1–7 | 20 of 23 rows do not have 3 cells. A sample row is `1. 10% or more polyols` and `Polyols may have laxative effect`. |
| Packaging Schedule IV | 16–20 | 3 (`SI.No.`, `Product Category`, `Types of Packaging materials`) | 3–7 | The first data cell is `1.` joined with `¹Hkkx IIIµ[k.M 4º`. |
| Advertising nutrition-claim table | 27–28 | 4 (`(1)` `(2)` `(3)` `(4)`) | 4–8 | Header and `Sl. No` / `Nutrient/ component` / `Claim` / `Conditions` are present. Some body rows split into extra cells. |
| Advertising Schedule II | 29–30 | 4 | 4–8 | One row starts with `¹Hkkx IIIµ[k.M 4º` and then fragments the English sentence: `o and the food is a source or high in ca`. |
| Advertising vitamin table | 30–31 | 3 (`SI. No.`, `Nutrients`, `Claims`) | 3 | This one stays aligned. A row is `1.`, `Vitamin A`, `Vitamin A helps against night blindness.` |

Column indexes are left-to-right positions of text on that baseline. They are not a checked grid.

## Most important weaknesses

1. A line that starts with `2. 304, 305` is accepted as a regulation. In the Health Supplements file that turns an INS-code table into regulations and then keeps that provision open until the real short title.
2. Schedule tables whose labels sit on separate lines, especially Schedule IV, are stored as a flat schedule. The largest block of regulatory table text in this corpus never becomes rows and columns.
3. Hindi or encoding-affected lines that still begin with an ASCII number become regulations. Packaging and Advertising both have a second, non-English "regulation 5" or "regulation 11" beside the English text.
4. An open provision is not suspended for an intervening Hindi or encoding page, and page-header glyphs are copied into the provision or into the first table cell.
5. Definition and note boundaries are only the opening line. A following quoted term can remain inside the previous sub-clause, and `Note.- (1)` can be typed as a regulation.

## Recommended changes, by impact

1. Reject a numbered heading unless the words after the number look like a title. A remainder that is mostly integers, INS codes, or measurement pairs (`3 2.5 6`, `Above 100 cm2`) should stay a table row. Do this before any other hierarchy change.
2. Build Schedule IV-style tables from repeated vertical fields: a header stack followed by records with the same field count. Keep each field's exact text and coordinates. Do not invent a value for a missing field.
3. Refuse to open a regulation, clause, or definition from a line whose spans are Hindi or encoding-problem text, even if the line starts with `5.` or `11.`. Leave that line unclassified, as the encoding-only lines already are.
4. While a provision or table is open, drop running headers and encoding mastheads (`¹Hkkx IIIµ[k.M 4º`, `THE GAZETTE OF INDIA`, a lone page number) instead of appending them. Suspend the open provision across a page that has no English body, and resume only for a lowercase continuation or the same printed marker.
5. After the first four fixes, widen definition detection to a quoted term plus `means` anywhere in the lettered item, and type `Note.-` as a paragraph. Still leave `term` empty when the quotation marks are not in the source.

No change recommended here should fill in a clause number that is not printed on the line, or mark a provision legally verified.
