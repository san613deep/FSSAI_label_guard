"""Command-line entry points for ingest, review, and the local web page."""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path

from labelguard.analysis.category import CATEGORY_LABELS, category_label
from labelguard.config import JOBS_DIR, OUTPUT_DIR
from labelguard.knowledge.ingest import ingest
from labelguard.pipeline import analyze_pdf
from labelguard.schemas import label_to_dict


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="labelguard", description="Local FSSAI label compliance review")
    commands = parser.add_subparsers(dest="command", required=True)

    commands.add_parser("ingest", help="Build the local provision store from the regulatory library")

    analyze = commands.add_parser("analyze", help="Review one label PDF and write an Excel workbook")
    analyze.add_argument("pdf")
    analyze.add_argument("--category", default="", choices=["", *CATEGORY_LABELS.keys()])
    analyze.add_argument("--out", default="")

    serve = commands.add_parser("serve", help="Start the local review page")
    serve.add_argument("--port", type=int, default=8000)

    traced = commands.add_parser("trace", help="Read a label with the local PDF reader and write a stage trace")
    traced.add_argument("pdf")
    traced.add_argument("--category", default="health_supplement")

    args = parser.parse_args(argv)
    if args.command == "ingest":
        return _ingest()
    if args.command == "analyze":
        return _analyze(Path(args.pdf), args.category, Path(args.out) if args.out else None)
    if args.command == "serve":
        return _serve(args.port)
    if args.command == "trace":
        return _trace(Path(args.pdf), args.category)
    return 2


def _ingest() -> int:
    result = ingest()
    print(f"Store: {result['store']}")
    print(f"Provisions: {result['provisions']}")
    missing = False
    for document in result["documents"]:
        state = "MISSING" if document["missing"] else f"{document['provisions']} provisions, {document['pages']} pages"
        print(f"- {document['id']}: {state}")
        missing = missing or document["missing"]
    return 1 if missing else 0


def _analyze(pdf_path: Path, category: str, output: Path | None) -> int:
    if not pdf_path.exists():
        print(f"PDF not found: {pdf_path}", file=sys.stderr)
        return 1
    job_dir = JOBS_DIR / f"cli-{uuid.uuid4().hex[:8]}"
    destination = output or (OUTPUT_DIR / f"{pdf_path.stem}_review.xlsx")

    def on_status(stage: str, message: str) -> None:
        print(f"[{stage}] {message}")

    result = analyze_pdf(
        pdf_path,
        job_dir=job_dir,
        on_status=on_status,
        category=category or None,
        output_path=destination,
    )
    (job_dir / "extraction.json").write_text(
        json.dumps(label_to_dict(result.label), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    if result.status == "needs_category":
        print("The product category needs confirmation.")
        print(f"Suggestion: {result.proposal.category} ({category_label(result.proposal.category)})")
        print(result.proposal.reason)
        print("Re-run with --category and one of: " + ", ".join(CATEGORY_LABELS))
        return 2
    summary = result.summary
    assert summary is not None
    print(f"Product: {summary.product_name or 'Not identified'}")
    print(f"Category: {summary.category_label}")
    print(
        f"Observations: {summary.total} "
        f"(high {summary.count('High')}, moderate {summary.count('Moderate')}, low {summary.count('Low')})"
    )
    print(f"Workbook: {result.workbook}")
    return 0


def _trace(pdf_path: Path, category: str) -> int:
    from labelguard.reader_pipeline import run_pdf

    trace = run_pdf(pdf_path, category=category)
    failed = [item for item in trace.data["stages"] if item["status"] != "ok"]
    print(f"Trace: {trace.path}")
    for item in trace.data["stages"]:
        print(f"- {item['status']:6} {item['stage']} ({item['system']})")
    return 1 if failed else 0


def _serve(port: int) -> int:
    import uvicorn

    uvicorn.run("labelguard.web.app:app", host="127.0.0.1", port=port, reload=False)
    return 0
