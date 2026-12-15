"""Run the local PDF reader, adapt its JSON, then run the compliance checks."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from labelguard.analysis.category import category_label, detect_category
from labelguard.analysis.checks import detect_diet_marks, run_checks
from labelguard.analysis.review import build_findings
from labelguard.config import DISCLAIMER, JOBS_DIR, OUTPUT_DIR, REVIEW_MODEL
from labelguard.extraction.reader_adapter import adapt_reconstruction, nutrition_pairs
from labelguard.knowledge.store import load_store
from labelguard.llm.ollama import OllamaClient
from labelguard.report.excel import write_workbook
from labelguard.schemas import Region, ReviewSummary, label_to_dict
from labelguard.trace import StageTrace

READER_ROOT = Path(r"c:\files\Desktop\label")


def read_label(pdf: Path, job_dir: Path) -> "ExtractedLabel | None":
    """Read a label with the smart box reader. None if that reader cannot build a label."""
    from labelguard.schemas import ExtractedLabel

    pdf = Path(pdf)
    job_dir = Path(job_dir)
    job_dir.mkdir(parents=True, exist_ok=True)
    if not pdf.is_file():
        return None
    try:
        _import_reader()
        from pdf_reader.inspect_pdfs import inspect_pdf, safe_name
        from pdf_reader.reconstruction.pipeline import reconstruct_file
    except Exception:
        return None
    try:
        inspection = inspect_pdf(pdf)
    except Exception:
        return None
    if not inspection or not inspection.get("page_count"):
        return None
    inspection_path = READER_ROOT / "pdf_reader" / "output" / safe_name(pdf.name) / "inspection.json"
    try:
        document = reconstruct_file(inspection_path, pdf)
    except Exception:
        return None
    if not document:
        return None
    (job_dir / "reconstruction.json").write_text(
        json.dumps(document, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    try:
        label = adapt_reconstruction(document)
    except Exception:
        return None
    if not (label.consumer_text or "").strip():
        return None
    try:
        for mark in detect_diet_marks(pdf):
            phrase = (
                "Vegetarian mark: green square-and-dot symbol"
                if mark == "vegetarian"
                else "Non-vegetarian mark: brown square-and-dot symbol"
            )
            label.regions.append(
                Region(content_type="veg_mark", text=phrase, source="pdf_reader", confidence=0.9)
            )
    except Exception:
        pass
    return label if isinstance(label, ExtractedLabel) else None


def run_pdf(pdf: Path, job_dir: Path | None = None, category: str = "health_supplement") -> StageTrace:
    pdf = Path(pdf)
    job_dir = job_dir or (JOBS_DIR / _safe(pdf.stem))
    job_dir.mkdir(parents=True, exist_ok=True)
    trace = StageTrace(pdf, job_dir / "trace.json")
    if not pdf.is_file():
        trace.add("inspect", "pdf_reader", "failed", {"pdf": str(pdf)}, {}, "PDF was not found.")
        return trace
    try:
        _import_reader()
        from pdf_reader.inspect_pdfs import inspect_pdf, safe_name
        from pdf_reader.reconstruction.critical_fields import compare_document, load_fixture
        from pdf_reader.reconstruction.pipeline import reconstruct_file
        from pdf_reader.reconstruction.visual_check import check_document
    except Exception as exc:
        trace.add("inspect", "pdf_reader", "failed", {"pdf": str(pdf)}, {}, f"{type(exc).__name__}: {exc}")
        return trace

    inspection = trace.call(
        "inspect",
        "pdf_reader",
        {"pdf": str(pdf)},
        lambda: inspect_pdf(pdf),
        lambda report: {
            "pages": report.get("page_count"),
            "characters": sum(int(page.get("extracted_character_count") or 0) for page in report.get("pages") or []),
        },
        lambda report, produced: (
            (produced["pages"] or 0) > 0 and produced["characters"] > 40,
            None if (produced["pages"] or 0) > 0 and produced["characters"] > 40 else "The PDF produced no readable text layer.",
        ),
    )
    if inspection is None:
        return trace
    inspection_path = READER_ROOT / "pdf_reader" / "output" / safe_name(pdf.name) / "inspection.json"
    document = {"pages": []}

    def on_stage(event: dict) -> None:
        trace.add(event["stage"], "pdf_reader", event["status"], event["input"], event["output"], event.get("error"))

    built = trace.call(
        "reconstruct",
        "pdf_reader",
        {"inspection": str(inspection_path)},
        lambda: reconstruct_file(inspection_path, pdf, on_stage=on_stage),
        lambda item: {
            "pages": item.get("page_count"),
            "blocks": sum(len(page.get("text_blocks") or []) for page in item.get("pages") or []),
            "nutrition_rows": len(nutrition_pairs(item)),
        },
        lambda item, produced: (
            produced["blocks"] > 0 and produced["nutrition_rows"] > 0,
            None if produced["blocks"] > 0 and produced["nutrition_rows"] > 0 else "Reconstruction did not produce nutrition key-value rows.",
        ),
    )
    if built is not None:
        document = built
    (job_dir / "reconstruction.json").write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")

    trace.call(
        "visual_check",
        "pdf_reader",
        {"pages": document.get("page_count")},
        lambda: check_document(document),
        lambda report: {
            "suspicious": report.get("suspicious_findings"),
            "ocr": report.get("ocr_status"),
        },
        lambda _report, _produced: (True, None),
    )
    trace.call(
        "critical_fields",
        "pdf_reader",
        {"source_file": document.get("source_file")},
        lambda: compare_document(document, load_fixture(document.get("source_file"))),
        lambda report: report.get("summary") or {},
        lambda report, _produced: (bool(report.get("fields") or report.get("note")), None),
    )

    label = trace.call(
        "adapt",
        "labelguard",
        {"nutrition_rows": len(nutrition_pairs(document))},
        lambda: adapt_reconstruction(document),
        lambda item: {
            "product_name": item.product_name,
            "regions": len(item.regions),
            "nutrition_rows": sum(len(region.nutrition_rows) for region in item.regions),
            "sample_pair": next((row for region in item.regions for row in region.nutrition_rows), {}),
        },
        lambda item, produced: _adapt_ok(item, produced),
    )
    if label is None:
        return trace
    for mark in detect_diet_marks(pdf):
        phrase = (
            "Vegetarian mark: green square-and-dot symbol"
            if mark == "vegetarian"
            else "Non-vegetarian mark: brown square-and-dot symbol"
        )
        label.regions.append(
            Region(content_type="veg_mark", text=phrase, source="pdf_reader", confidence=0.9)
        )
    (job_dir / "extraction.json").write_text(
        json.dumps(label_to_dict(label), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    proposal = trace.call(
        "category",
        "labelguard",
        {"product_name": label.product_name},
        lambda: detect_category(label),
        lambda item: {"category": item.category, "confidence": item.confidence, "reason": item.reason},
        lambda item, _produced: (bool(item.category), None if item.category else "No category was detected."),
    )
    chosen = category or (proposal.category if proposal is not None else "health_supplement")

    provisions = trace.call(
        "retrieve",
        "labelguard",
        {"category": chosen},
        load_store,
        lambda items: {"provisions": len(items)},
        lambda items, produced: (produced["provisions"] > 0, None if produced["provisions"] > 0 else "The local provision store is empty."),
    ) or []
    outcomes = trace.call(
        "checks",
        "labelguard",
        {"category": chosen, "regions": len(label.regions)},
        lambda: run_checks(label, chosen),
        lambda items: {"findings": len(items), "ids": [item.check_id for item in items]},
        lambda items, _produced: (isinstance(items, list), None),
    )
    if outcomes is None:
        return trace

    def review():
        client = OllamaClient()
        model, note = client.resolve(REVIEW_MODEL, need_vision=False)
        findings, wording, regulations = build_findings(
            label,
            chosen,
            outcomes,
            provisions,
            client=client if model else None,
            review_model=model,
        )
        return findings, wording, regulations, note

    reviewed = trace.call(
        "review",
        "labelguard",
        {"checks": len(outcomes)},
        review,
        lambda item: {"findings": len(item[0]), "model_note": item[1], "resolve_note": item[3]},
        lambda item, produced: (produced["findings"] > 0 or len(outcomes) == 0, None if produced["findings"] > 0 or not outcomes else "Checks did not become findings."),
    )
    if reviewed is None:
        return trace
    findings, wording, regulations, resolve_note = reviewed
    summary = ReviewSummary(
        product_name=label.product_name,
        product_category=chosen,
        category_label=category_label(chosen),
        regulations_reviewed=regulations,
        artwork_excluded=label.artwork_notes,
        model_note=" ".join(part for part in (resolve_note, wording) if part),
        disclaimer=DISCLAIMER,
        findings=findings,
    )
    destination = OUTPUT_DIR / f"{_safe(pdf.stem)}_review.xlsx"
    written = trace.call(
        "excel",
        "labelguard",
        {"findings": len(findings)},
        lambda: _write(destination, summary, label),
        lambda path: {"workbook": str(path), "bytes": path.stat().st_size},
        lambda path, produced: (produced["bytes"] > 0, None if produced["bytes"] > 0 else "The workbook is empty."),
    )
    if written is not None:
        trace.add("done", "labelguard", "ok", {"pdf": pdf.name}, {"workbook": str(written), "trace": str(trace.path)})
    return trace


def _adapt_ok(label, produced: dict) -> tuple[bool, str | None]:
    pair = produced["sample_pair"]
    if produced["nutrition_rows"] < 1:
        return False, "No nutrition row was converted to nutrient, amount, unit, and percent RDA."
    if not {"nutrient", "amount", "unit", "rda"} <= set(pair):
        return False, "A nutrition pair is missing nutrient, amount, unit, or rda."
    if not label.product_name:
        return False, "The printed product name was not separated from the file name."
    text = label.consumer_text.lower()
    if "ingredient" not in text:
        return False, "Ingredients text was not carried into the label object."
    return True, None


def _write(path: Path, summary: ReviewSummary, label) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    write_workbook(path, summary, label=label)
    return path


def _import_reader() -> None:
    root = str(READER_ROOT)
    if root not in sys.path:
        sys.path.insert(0, root)


def _safe(name: str) -> str:
    return "".join(char if char.isalnum() else "_" for char in name).strip("_")
