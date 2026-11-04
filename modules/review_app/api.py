"""HTTP boundary for one local review workflow.

The application accepts a PDF, runs the existing pipeline in the request, and
returns job status, a structured result, or the Excel workbook. It does not
serve regulatory store paths.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from .jobs import JobNotFound, JobStateError, JobStatus, UploadRejected, artifact_path, create_job, get_job
from .orchestrator import run_review_job
from .results import ReviewResult, get_result


def create_app(jobs_root: Path | None = None) -> FastAPI:
    """Build the review API. Tests pass a temporary jobs root."""
    app = FastAPI(title="LabelGuard review")

    @app.post("/jobs", status_code=201)
    async def upload_job(file: UploadFile = File(...)):
        body = await file.read()
        try:
            return create_job(file.filename or "", body, jobs_root)
        except UploadRejected as error:
            raise HTTPException(status_code=400, detail=str(error)) from error

    @app.post("/jobs/{job_id}/run")
    def run_job(job_id: str):
        try:
            return run_review_job(job_id, jobs_root)
        except JobNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except JobStateError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.get("/jobs/{job_id}")
    def read_job(job_id: str):
        try:
            return get_job(job_id, jobs_root)
        except JobNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error

    @app.get("/jobs/{job_id}/result", response_model=ReviewResult)
    def read_result(job_id: str):
        try:
            return get_result(job_id, jobs_root)
        except JobNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        except JobStateError as error:
            raise HTTPException(status_code=409, detail=str(error)) from error

    @app.get("/jobs/{job_id}/workbook")
    def download_workbook(job_id: str):
        try:
            job = get_job(job_id, jobs_root)
        except JobNotFound as error:
            raise HTTPException(status_code=404, detail=str(error)) from error
        workbook = artifact_path(job.job_id, "review.xlsx", jobs_root)
        if job.status != JobStatus.COMPLETED or not workbook.is_file():
            raise HTTPException(status_code=404, detail="The workbook is not available.")
        return FileResponse(
            workbook,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            filename=f"{job.job_id}-review.xlsx",
        )

    return app


app = create_app()
