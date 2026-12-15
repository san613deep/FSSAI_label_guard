"""Run extraction, category confirmation, review, and the Excel workbook."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from labelguard.analysis.category import category_label, detect_category
from labelguard.analysis.checks import run_checks
from labelguard.analysis.review import build_findings
from labelguard.config import (
    CATEGORY_CONFIRM_THRESHOLD,
    DISCLAIMER,
    REVIEW_MODEL,
    VISION_MODEL,
    structured_classify_enabled,
)
from labelguard.extraction.pipeline import extract_label
from labelguard.knowledge.store import load_store
from labelguard.llm.ollama import OllamaClient
from labelguard.report.excel import write_workbook
from labelguard.schemas import CategoryProposal, ExtractedLabel, ReviewSummary


@dataclass
class AnalysisResult:
    status: str
    label: ExtractedLabel
    proposal: CategoryProposal
    summary: ReviewSummary | None = None
    workbook: Path | None = None
    message: str = ""


def analyze_pdf(
    pdf_path: Path,
    *,
    job_dir: Path,
    on_status,
    category: str | None = None,
    output_path: Path | None = None,
    resume: ExtractedLabel | None = None,
    client: OllamaClient | None = None,
    store_path: Path | None = None,
    use_vision: bool = True,
    product_name_hint: str = "",
) -> AnalysisResult:
    job_dir.mkdir(parents=True, exist_ok=True)
    model_client = client
    review_model = None
    model_notes: list[str] = []
    if model_client is None:
        model_client = OllamaClient()
    vision_model = None
    vision_note = ""
    if use_vision:
        resolved_vision, vision_note = model_client.resolve(VISION_MODEL, need_vision=True)
        vision_model = resolved_vision
    resolved_review, review_note = model_client.resolve(REVIEW_MODEL, need_vision=False)
    review_model = resolved_review
    if use_vision and vision_note:
        model_notes.append(vision_note)
    if review_note and review_note != vision_note:
        model_notes.append(review_note)
    if resume is None:
        from labelguard.extraction.combine import combine_label

        label = combine_label(
            pdf_path,
            job_dir,
            on_status,
            client=model_client if use_vision and vision_model else None,
            vision_model=vision_model if use_vision else None,
            product_name_hint=product_name_hint,
        )
        if not (label.product_name or label.consumer_text):
            on_status("extract", "Reading positioned text")
            label = extract_label(
                pdf_path,
                job_dir,
                on_status,
                client=model_client if use_vision and vision_model else None,
                vision_model=vision_model if use_vision else None,
            )
    else:
        label = resume
    if structured_classify_enabled():
        from labelguard.extraction.structured_classify import classify_label, write_classified

        on_status("classify", "Classifying extracted text into label sections")
        classify_label(
            label,
            client=model_client if review_model else None,
            text_model=review_model,
        )
        write_classified(job_dir / "classified.json", label.classified)
    if review_model and model_client is not None and hasattr(model_client, "chat"):
        from labelguard.analysis.grammar import flag_grammar

        on_status("review", "Checking grammar in the extracted text")
        label.grammar_flags = flag_grammar(model_client, review_model, label)
    proposal = detect_category(label)
    chosen = (category or "").strip()
    if not chosen:
        if proposal.confidence < CATEGORY_CONFIRM_THRESHOLD:
            on_status("needs_category", "Confirm the product category to continue")
            return AnalysisResult(
                status="needs_category",
                label=label,
                proposal=proposal,
                message=proposal.reason,
            )
        chosen = proposal.category
    on_status("retrieve", "Selecting regulatory provisions")
    provisions = load_store(store_path)
    outcomes = run_checks(label, chosen)
    on_status("review", "Drafting findings with the local model" if review_model else "Applying the local checklist")
    findings, wording_note, regulations = build_findings(
        label,
        chosen,
        outcomes,
        provisions,
        client=model_client if review_model else None,
        review_model=review_model,
    )
    if wording_note:
        model_notes.append(wording_note)
    summary = ReviewSummary(
        product_name=label.product_name,
        product_category=chosen,
        category_label=category_label(chosen),
        regulations_reviewed=regulations,
        artwork_excluded=label.artwork_notes,
        model_note=" ".join(note for note in model_notes if note),
        disclaimer=DISCLAIMER,
        findings=findings,
    )
    on_status("write", "Writing the Excel workbook")
    destination = output_path or (job_dir / "compliance_review.xlsx")
    write_workbook(destination, summary, label=label)
    on_status("done", "Review complete")
    return AnalysisResult(
        status="done",
        label=label,
        proposal=proposal,
        summary=summary,
        workbook=destination,
        message="Review complete",
    )
