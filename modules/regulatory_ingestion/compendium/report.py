"""Write the compendium comparison report.

The report describes extraction and comparison evidence. Matching text is
not described as legal verification.
"""

from __future__ import annotations

from pathlib import Path


def default_report_path() -> Path:
    return (
        Path(__file__).resolve().parents[1]
        / "COMPENDIUM_COMPARISON_REPORT.md"
    )


def render_report(
    extractions: list[dict],
    classified: list[dict],
    comparisons: list[dict],
    unavailable: list[dict],
) -> str:
    by_extraction = {item["document_id"]: item for item in extractions}
    by_class = {item["document_id"]: item for item in classified}
    lines = [
        "# Compendium comparison report",
        "",
        "FSSAI compendiums are reference documents. The regulations page says a compendium cannot be considered a legal document, and that the original Gazette notifications and amendments prevail where the compendium overlaps or is in error.",
        "",
        "This report does not verify any provision. An exact text match only means the comparison key was the same. It does not decide which wording is legally operative.",
        "",
        "## Extraction counts",
        "",
        "| Document | Filename | Pages | Version label | Encoding-warning pages | Checksum matches manifest | PyMuPDF status |",
        "|---|---|---:|---|---:|---|---|",
    ]
    for item in extractions:
        summary = item["summary"]
        lines.append(
            "| {document_id} | {filename} | {pages} | {version} | {encoding} | {checksum} | {status} |".format(
                document_id=item["document_id"],
                filename=_cell(item.get("original_filename")),
                pages=item.get("page_count"),
                version=_cell(item.get("version_label") or "—"),
                encoding=len(summary.get("encoding_warning_pages") or []),
                checksum=item.get("checksum_matches_manifest"),
                status=item.get("document_extraction_status"),
            )
        )
    lines.extend([
        "",
        f"Downloaded compendiums extracted: {len(extractions)}.",
        f"Compendium records with no PDF: {len(unavailable)}.",
        "",
        "## Unavailable compendium files",
        "",
    ])
    if not unavailable:
        lines.append("Every selected compendium record had a local PDF.")
    for record in unavailable:
        lines.append(
            f"- `{record['document_id']}`: no PDF is stored. Source URL: {record.get('source_url') or '—'}."
        )
    lines.extend(["", "## Classification counts", ""])
    lines.append("| Document | Provisions | Regulations | Clauses | Definitions | Tables | Schedules | Appendices | Headings | Unclassified |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for item in classified:
        counts = item["summary"]["provision_counts_by_type"]
        lines.append(
            "| {document_id} | {total} | {regulation} | {clause} | {definition} | {table} | {schedule} | {appendix} | {heading} | {unclassified} |".format(
                document_id=item["document_id"],
                total=item["summary"]["provision_count"],
                regulation=counts.get("regulation", 0),
                clause=counts.get("clause", 0),
                definition=counts.get("definition", 0),
                table=counts.get("table", 0),
                schedule=counts.get("schedule", 0),
                appendix=counts.get("appendix", 0),
                heading=counts.get("heading", 0),
                unclassified=counts.get("unclassified", 0),
            )
        )
    lines.extend([
        "",
        "Amendment-number reference entries are kept as their own provisions. They are reference text, not regulations, and they are not merged with Gazette provisions.",
        "",
        "## Comparison counts",
        "",
    ])
    lines.append("| Document | Exact text | Text differences | Compendium only | Gazette only | Possible missing-amendment flags | Unmatched or ambiguous |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|")
    for item in comparisons:
        counts = item["counts"]
        lines.append(
            "| {document_id} | {exact} | {difference} | {compendium_only} | {original_only} | {missing} | {ambiguous} |".format(
                document_id=item["compendium_document_id"],
                exact=counts["exact_text_matches"],
                difference=counts["text_differences"],
                compendium_only=counts["compendium_only"],
                original_only=counts["original_only"],
                missing=counts["possible_missing_amendments"],
                ambiguous=counts["unmatched_or_ambiguous"],
            )
        )
    lines.extend([
        "",
        "## Unmatched provisions",
        "",
        "Unmatched compendium text, ambiguous pairs, and Gazette provisions with no compendium pair are listed here with PDF page numbers. The excerpts are copies of source text.",
        "",
    ])
    for item in comparisons:
        if item["compendium_document_id"].startswith("fssai-food-products-additives-compendium-"):
            continue
        lines.extend(_examples(item))
    food = [item for item in comparisons if item["compendium_document_id"].startswith("fssai-food-products-additives-compendium-")]
    if food:
        lines.extend([
            "### Food Products Standards chapters and appendices",
            "",
            "These files stay independent. The library has no parsed Gazette provision file for the 2011 Food Products Standards regulation, so their classified provisions are compendium-only and their unclassified lines stay unmatched.",
            "",
        ])
        for item in food:
            ambiguous = item["counts"]["unmatched_or_ambiguous"]
            only = item["counts"]["compendium_only"]
            lines.append(
                f"- `{item['compendium_document_id']}`: {only} compendium-only structural provisions, {ambiguous} unmatched or ambiguous provisions."
            )
    lines.extend(["", "## Amendment coverage warnings", ""])
    for item in comparisons:
        lines.append(f"### `{item['compendium_document_id']}`")
        lines.append("")
        warnings = item.get("amendment_coverage_warnings") or ["No amendment-coverage statement was available."]
        for warning in warnings:
            lines.append(f"- {warning}")
        review = item["review_flags"]
        lines.append(
            f"- Hindi or encoding provisions flagged for review: {review['encoding_or_hindi_provisions']}."
        )
        lines.append(
            f"- Tables with uncertain left-to-right alignment flagged for review: {review['uncertain_table_alignment']}."
        )
        lines.append("")
    lines.extend([
        "## Limitations",
        "",
        "- Compendium provisions are stored separately and are not merged into Gazette provision records.",
        "- `legal_verification` is `not_verified` on every compendium provision and every comparison row.",
        "- `operative_wording` is `not_decided` wherever the compendium and the Gazette differ, and also where they match.",
        "- The match key ignores whitespace and printed version labels. The stored source text is the PDF text.",
        "- A printed number that appears in the Gazette file and not in the compendium is a review flag. It can be a later amendment or a difference in how the two parsers split the page.",
        "- Hindi text and Devanagari font-encoding problems are retained and flagged. They are not repaired and they are not used as wording evidence.",
        "- Table columns are text positions from left to right. Alignment is flagged for review and is not treated as a verified grid.",
        "- Version labels are the labels printed on the compendium. They are not recorded here as publication dates or effective dates.",
        "- Food Products Standards has no downloaded principal Gazette PDF in this library, so those chapters cannot be paired with Gazette provisions.",
        "- Chapter 2.11 and the contaminants compendium were not extracted because no official PDF was available.",
        "- The extraction module, the Gazette provision parser, the compliance engine, the source PDFs, and the manifest legal fields were not modified.",
        "",
    ])
    _ = by_extraction, by_class
    return "\n".join(lines)


def write_report(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _examples(item: dict) -> list[str]:
    lines = [f"### `{item['compendium_document_id']}`", ""]
    lines.extend(_sample("Compendium only", item["compendium_only"], "compendium"))
    lines.extend(_sample("Gazette only", item["original_only"], "original"))
    lines.extend(_sample("Ambiguous or unclassified", item["unmatched_or_ambiguous"], "ambiguous"))
    lines.extend(_sample("Text differences", item["text_differences"], "difference"))
    return lines


def _sample(title: str, rows: list[dict], kind: str) -> list[str]:
    lines = [f"**{title}:** {len(rows)}.", ""]
    for row in rows[:3]:
        if kind == "difference":
            lines.append(
                "- Compendium `{compendium}` pages {cpages}; Gazette `{original}` pages {opages}. "
                "Operative wording was not decided. Compendium excerpt: {ctext} Gazette excerpt: {otext}".format(
                    compendium=row["compendium_provision_id"],
                    original=row["original_provision_id"],
                    cpages=_page_label(row["compendium_pages"]),
                    opages=_page_label(row["original_pages"]),
                    ctext=row["compendium_text_excerpt"],
                    otext=row["original_text_excerpt"],
                )
            )
        elif kind == "ambiguous":
            lines.append(
                "- `{provision}` pages {pages}. Reason: {reason}. Excerpt: {text}".format(
                    provision=row.get("compendium_provision_id"),
                    pages=_page_label(row.get("compendium_pages") or {}),
                    reason=row.get("reason"),
                    text=row.get("compendium_text_excerpt"),
                )
            )
        else:
            lines.append(
                "- `{provision}` ({typed}) pages {pages}. Excerpt: {text}".format(
                    provision=row["provision_id"],
                    typed=row["provision_type"],
                    pages=_page_label(row["pages"]),
                    text=row["text_excerpt"],
                )
            )
    lines.append("")
    return lines


def _page_label(pages: dict) -> str:
    if not pages:
        return "—"
    start = pages.get("pdf_page_start")
    end = pages.get("pdf_page_end")
    if start == end:
        return str(start)
    return f"{start}–{end}"


def _cell(value: str) -> str:
    return str(value).replace("|", "/")
