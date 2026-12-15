"""Local upload, review, and Excel download API."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from labelguard.analysis.category import CATEGORY_LABELS, category_label
from labelguard.config import JOBS_DIR, REVIEW_MODEL, STORE_PATH, VISION_MODEL, tesseract_cmd
from labelguard.knowledge.store import load_store
from labelguard.llm.ollama import OllamaClient
from labelguard.pipeline import analyze_pdf
from labelguard.schemas import finding_to_dict, label_from_dict, label_to_dict

app = FastAPI(title="FSSAI Label Compliance")
STATIC = Path(__file__).parent / "static"
app.mount("/static", StaticFiles(directory=STATIC), name="static")

_jobs: dict[str, dict] = {}
_jobs_lock = threading.Lock()
_analysis_lock = threading.Lock()


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/health")
def health():
    client = OllamaClient()
    try:
        vision, vision_note = client.resolve(VISION_MODEL, need_vision=True)
        review, review_note = client.resolve(REVIEW_MODEL, need_vision=False)
        ollama_up = True
    except Exception as exc:  # pragma: no cover - resolve already catches connection errors
        vision, review, vision_note, review_note = None, None, str(exc), ""
        ollama_up = False
    provisions = 0
    store_ready = STORE_PATH.exists()
    if store_ready:
        try:
            provisions = len(load_store())
        except Exception:
            store_ready = False
    tesseract = Path(tesseract_cmd()).exists() if tesseract_cmd() != "tesseract" else True
    return {
        "ollama": ollama_up,
        "vision_model": vision,
        "review_model": review,
        "model_note": " ".join(note for note in (vision_note, review_note) if note),
        "tesseract": tesseract,
        "tesseract_cmd": tesseract_cmd(),
        "store_ready": store_ready,
        "provisions": provisions,
        "categories": [{"id": key, "label": value} for key, value in CATEGORY_LABELS.items()],
    }


def report_filename(product: str, job_id: str, when: datetime | None = None) -> str:
    stamp = (when or datetime.now()).strftime("%Y%m%d_%H%M%S")
    raw = " ".join((product or "label").split()) or "label"
    safe = "".join(char if char.isalnum() or char in "-_" else "_" for char in raw)
    safe = "_".join(part for part in safe.split("_") if part)[:50] or "label"
    short = "".join(char for char in job_id if char.isalnum())[:8] or "job"
    return f"{safe}_{short}_{stamp}_compliance_review.xlsx"


def wants_vision(value: str) -> bool:
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


@app.post("/api/jobs")
async def create_job(
    file: UploadFile = File(...),
    category: str = Form(""),
    use_vision: str = Form("true"),
    product_name: str = Form(""),
):
    _require_store()
    if category and category not in CATEGORY_LABELS:
        raise HTTPException(status_code=400, detail="Unknown product category.")
    filename = file.filename or "label.pdf"
    if not filename.lower().endswith(".pdf"):
        raise HTTPException(status_code=400, detail="Upload a PDF label.")
    job_id = uuid.uuid4().hex[:12]
    job_dir = JOBS_DIR / job_id
    job_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = job_dir / "source.pdf"
    pdf_path.write_bytes(await file.read())
    from labelguard.extraction.pdf_inspect import UnreadablePdf, open_pdf

    try:
        open_pdf(pdf_path).close()
    except UnreadablePdf as exc:
        pdf_path.unlink(missing_ok=True)
        job_dir.rmdir()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _put(job_id, {"id": job_id, "status": "queued", "message": "Waiting to start", "category": category})
    thread = threading.Thread(
        target=_run,
        args=(job_id, pdf_path, category, None, wants_vision(use_vision), " ".join(product_name.split())),
        daemon=True,
    )
    thread.start()
    return {"id": job_id}


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str):
    job = _get(job_id)
    return {
        "id": job_id,
        "status": job["status"],
        "message": job.get("message") or "",
        "category_proposal": job.get("proposal"),
        "summary": job.get("summary"),
        "findings": job.get("findings") or [],
    }


@app.post("/api/jobs/{job_id}/category")
def confirm_category(job_id: str, payload: dict):
    category = str(payload.get("category") or "")
    if category not in CATEGORY_LABELS:
        raise HTTPException(status_code=400, detail="Choose a product category.")
    job = _get(job_id)
    if job["status"] not in {"needs_category", "done", "error"}:
        raise HTTPException(status_code=409, detail="This review is still running.")
    extraction_path = JOBS_DIR / job_id / "extraction.json"
    if not extraction_path.exists():
        raise HTTPException(status_code=409, detail="The label has not been read yet.")
    _put(job_id, {**job, "status": "queued", "message": "Continuing with the confirmed category", "category": category})
    thread = threading.Thread(
        target=_run,
        args=(job_id, JOBS_DIR / job_id / "source.pdf", category, extraction_path),
        daemon=True,
    )
    thread.start()
    return {"id": job_id, "status": "queued"}


@app.get("/api/jobs/{job_id}/report")
def download(job_id: str):
    job = _get(job_id)
    path = job.get("workbook")
    if job["status"] != "done" or not path or not Path(path).exists():
        raise HTTPException(status_code=409, detail="The workbook is not ready.")
    product = ((job.get("summary") or {}).get("product_name") or "label").strip() or "label"
    return FileResponse(
        path,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        filename=report_filename(product, job_id),
    )


def _run(
    job_id: str,
    pdf_path: Path,
    category: str,
    extraction_path: Path | None,
    use_vision: bool = True,
    product_name_hint: str = "",
) -> None:
    def on_status(stage: str, message: str) -> None:
        with _jobs_lock:
            current = _jobs.get(job_id, {"id": job_id})
            current["status"] = stage
            current["message"] = message
            _jobs[job_id] = current

    try:
        resume = None
        if extraction_path is not None:
            resume = label_from_dict(json.loads(extraction_path.read_text(encoding="utf-8")))
        with _analysis_lock:
            result = analyze_pdf(
                pdf_path,
                job_dir=JOBS_DIR / job_id,
                on_status=on_status,
                category=category or None,
                resume=resume,
                use_vision=use_vision,
                product_name_hint=product_name_hint,
            )
        saved = JOBS_DIR / job_id / "extraction.json"
        saved.write_text(json.dumps(label_to_dict(result.label), ensure_ascii=False, indent=2), encoding="utf-8")
        payload = {
            "id": job_id,
            "status": result.status,
            "message": result.message,
            "proposal": {
                "category": result.proposal.category,
                "label": category_label(result.proposal.category),
                "confidence": result.proposal.confidence,
                "reason": result.proposal.reason,
            },
        }
        if result.summary is not None:
            payload["summary"] = {
                "product_name": result.summary.product_name,
                "product_category": result.summary.product_category,
                "category_label": result.summary.category_label,
                "regulations_reviewed": result.summary.regulations_reviewed,
                "total": result.summary.total,
                "high": result.summary.count("High"),
                "moderate": result.summary.count("Moderate"),
                "low": result.summary.count("Low"),
                "artwork_excluded": result.summary.artwork_excluded,
                "model_note": result.summary.model_note,
                "disclaimer": result.summary.disclaimer,
                "major_issues": [
                    f"{finding.label_element}: {finding.deficiency}"
                    for finding in result.summary.findings
                    if finding.risk_category == "High"
                ][:8],
            }
            payload["findings"] = [finding_to_dict(finding) for finding in result.summary.findings]
            payload["workbook"] = str(result.workbook) if result.workbook else ""
        _put(job_id, payload)
    except Exception as exc:
        _put(job_id, {"id": job_id, "status": "error", "message": str(exc)})


def _require_store() -> None:
    if not STORE_PATH.exists():
        raise HTTPException(status_code=400, detail="The regulatory store is empty. Run python -m labelguard ingest first.")


def _get(job_id: str) -> dict:
    with _jobs_lock:
        job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Review not found.")
    return job


def _put(job_id: str, payload: dict) -> None:
    with _jobs_lock:
        _jobs[job_id] = payload
