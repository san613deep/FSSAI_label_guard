"""Write the amendment reconciliation report."""

from __future__ import annotations

from pathlib import Path

from .acquire import PRIORITY_IDS


def default_report_path() -> Path:
    return Path(__file__).resolve().parents[1] / "AMENDMENT_RECONCILIATION_REPORT.md"


def render_report(amendments: list[dict]) -> str:
    downloaded = [item for item in amendments if item["download_status"] != "unavailable"]
    missing = [item for item in amendments if item["download_status"] == "unavailable"]
    lines = [
        "# Amendment reconciliation report",
        "",
        "Every amendment provision and comparison in this report has legal verification status `not_verified`.",
        "Where a notification's wording is ambiguous, or both the earlier wording and the amended wording appear in a compendium, applicability and supersession stay `not_decided`.",
        "",
        "## Downloaded amendments",
        "",
        f"Official Gazette PDFs downloaded: {len(downloaded)}.",
        f"Unavailable official PDFs: {len(missing)}.",
        "",
        "### Priority notifications",
        "",
        "| Document | Filename | Pages | Checksum | Parent | Changes | Unresolved | Legal verification |",
        "|---|---|---:|---|---|---:|---:|---|",
    ]
    by_id = {item["document_id"]: item for item in amendments}
    for document_id in PRIORITY_IDS:
        item = by_id.get(document_id)
        if item is None:
            lines.append(f"| {document_id} | — | — | — | — | — | — | not in the official listing |")
            continue
        lines.append(_summary_row(item))
    lines.extend(["", "### All downloaded notifications", ""])
    lines.append("| Document | Filename | Pages | Parent | Inserted | Replaced | Deleted | Added | Unresolved |")
    lines.append("|---|---|---:|---|---:|---:|---:|---:|---:|")
    for item in downloaded:
        counts = item["counts"]
        lines.append(
            "| {document_id} | {filename} | {pages} | {parent} | {inserted} | {replaced} | {deleted} | {added} | {unresolved} |".format(
                document_id=item["document_id"],
                filename=_cell(item.get("filename")),
                pages=item.get("page_count"),
                parent=item.get("parent_document_id"),
                inserted=counts.get("inserted", 0),
                replaced=counts.get("replaced", 0),
                deleted=counts.get("deleted", 0),
                added=counts.get("added", 0),
                unresolved=counts.get("unresolved", 0),
            )
        )
    lines.extend(["", "## Missing amendments", ""])
    if not missing:
        lines.append("Every official PDF link in the selected listings returned a PDF.")
    for item in missing:
        lines.append(
            f"- `{item['document_id']}`: {item.get('source_url')} was unavailable. No substitute PDF was stored."
        )
    lines.extend(["", "## Changes detected", ""])
    lines.append("The excerpts below are copied from the Gazette page. The original wording and the amendment wording are both kept.")
    lines.append("")
    for document_id in PRIORITY_IDS:
        item = by_id.get(document_id)
        if item is None or item["download_status"] == "unavailable":
            continue
        lines.extend(_change_section(item))
    lines.extend(["", "## Unresolved conflicts", ""])
    conflicts = [
        (item, conflict)
        for item in amendments
        for conflict in item.get("unresolved_conflicts") or []
    ]
    if not conflicts:
        lines.append("No ambiguous instruction or competing compendium wording was recorded.")
    for item, conflict in conflicts[:40]:
        lines.append(
            "- `{document}` Gazette page {page}: {reason} Excerpt: {excerpt}".format(
                document=item["document_id"],
                page=conflict.get("pdf_page_number"),
                reason=conflict.get("reason"),
                excerpt=conflict.get("gazette_excerpt"),
            )
        )
    if len(conflicts) > 40:
        lines.append(f"- {len(conflicts) - 40} further unresolved conflicts are stored in the amendment JSON files.")
    lines.extend([
        "",
        "## Legal verification status",
        "",
        f"Downloaded notifications: {len(downloaded)}. Unavailable notifications: {len(missing)}.",
        "Legal verification status for every downloaded amendment and every detected change: `not_verified`.",
        "Applicability: `not_decided`. Supersession: `not_decided`.",
        "The FSSAI listing Date remains separate from publication_date and effective_date. Those fields are filled only from an explicit Gazette dateline or commencement sentence.",
        "Compendiums were not used as substitutes for a missing Gazette notification.",
        "Original principal PDFs were not modified.",
        "",
    ])
    return "\n".join(lines)


def write_report(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _summary_row(item: dict) -> str:
    if item["download_status"] == "unavailable":
        return f"| {item['document_id']} | unavailable | — | — | {item.get('parent_document_id')} | — | — | not_verified |"
    counts = item["counts"]
    changes = counts.get("inserted", 0) + counts.get("replaced", 0) + counts.get("deleted", 0) + counts.get("added", 0)
    checksum = item.get("checksum_sha256") or ""
    return "| {document_id} | {filename} | {pages} | `{checksum}` | {parent} | {changes} | {unresolved} | not_verified |".format(
        document_id=item["document_id"],
        filename=_cell(item.get("filename")),
        pages=item.get("page_count"),
        checksum=checksum,
        parent=item.get("parent_document_id"),
        changes=changes,
        unresolved=counts.get("unresolved", 0),
    )


def _change_section(item: dict) -> list[str]:
    lines = [f"### `{item['document_id']}`", ""]
    if not item["changes"]:
        lines.append("No explicit insert, replace, delete, or add instruction was detected.")
        lines.append("")
        return lines
    for change in item["changes"][:8]:
        lines.append(
            "- {kind} on Gazette page {page}. Original wording: {original} Amendment wording: {amendment} "
            "Original regulation pages: {original_pages}. Legal verification: not_verified. Applicability: not_decided.".format(
                kind=change["change_type"],
                page=change["pdf_page_number"],
                original=change.get("original_wording") or "—",
                amendment=change.get("amendment_wording") or "—",
                original_pages=change.get("original_regulation_pages") or "—",
            )
        )
    if len(item["changes"]) > 8:
        lines.append(f"- {len(item['changes']) - 8} further changes are stored in the amendment JSON.")
    lines.append("")
    return lines


def _cell(value) -> str:
    return str(value or "—").replace("|", "/")
