"""Persistent review jobs stored outside the regulatory evidence stores.

A job records an upload and its processing state. It does not store provision
text, reviewer decisions, or a legal verdict.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from uuid import uuid4

from pydantic import BaseModel, ConfigDict

from modules.knowledge_base.provision_registry import project_root


JOB_ID_PATTERN = re.compile(r"^[0-9a-f]{32}$")

_FORBIDDEN_DIRECTORIES = (
    "verified_provisions",
    "curated_legal",
    "curated_rule_packets",
    "regulatory_raw",
    "regulatory_processed",
)


class JobStatus(str, Enum):
    UPLOADED = "uploaded"
    PROCESSING = "processing"
    COMPLETED = "completed"
    FAILED = "failed"


class UploadRejected(ValueError):
    """The upload was rejected before a job directory was created."""


class JobNotFound(LookupError):
    """No review job exists for this id."""


class JobStateError(RuntimeError):
    """The job cannot accept this action in its current state."""


class UnsafePath(ValueError):
    """A destination escaped the jobs root or entered a regulatory store."""


class ReviewJob(BaseModel):
    model_config = ConfigDict(extra="forbid")

    job_id: str
    original_filename: str
    status: JobStatus
    status_history: list[JobStatus]
    uploaded_at: str
    processing_started_at: str | None = None
    finished_at: str | None = None
    error_type: str | None = None
    error_message: str | None = None


def default_jobs_root() -> Path:
    return project_root() / "data" / "jobs"


def create_job(filename: str, body: bytes, jobs_root: Path | None = None) -> ReviewJob:
    """Store one PDF upload and return the job in uploaded status."""
    original_filename = Path(filename).name
    if not original_filename.lower().endswith(".pdf"):
        raise UploadRejected("The upload must be a PDF file.")
    if not body:
        raise UploadRejected("The upload is empty.")

    root = _prepare_root(jobs_root)
    job_id = uuid4().hex
    directory = job_directory(job_id, root)
    (directory / "input").mkdir(parents=True)
    (directory / "work").mkdir()
    guarded = guarded_destination(directory / "input" / "original.pdf", root)
    guarded.write_bytes(body)
    job = ReviewJob(
        job_id=job_id,
        original_filename=original_filename,
        status=JobStatus.UPLOADED,
        status_history=[JobStatus.UPLOADED],
        uploaded_at=_timestamp(),
    )
    _save_job(job, root)
    return job


def get_job(job_id: str, jobs_root: Path | None = None) -> ReviewJob:
    """Load one job. Invalid and unknown ids are both missing jobs."""
    root = _prepare_root(jobs_root)
    path = _job_json_path(job_id, root)
    if not path.is_file():
        raise JobNotFound(f"Review job {job_id} was not found.")
    return ReviewJob.model_validate_json(path.read_text(encoding="utf-8"))


def job_directory(job_id: str, jobs_root: Path | None = None) -> Path:
    """Return the directory for one job id inside the jobs root."""
    root = _prepare_root(jobs_root)
    if not JOB_ID_PATTERN.fullmatch(job_id):
        raise JobNotFound(f"Review job {job_id} was not found.")
    return guarded_destination(root / job_id, root)


def artifact_path(job_id: str, name: str, jobs_root: Path | None = None) -> Path:
    """Return one work-file path after the safety checks."""
    root = _prepare_root(jobs_root)
    return guarded_destination(job_directory(job_id, root) / "work" / name, root)


def write_json_artifact(job_id: str, name: str, payload, jobs_root: Path | None = None) -> Path:
    """Write one JSON artifact inside the job work directory."""
    path = artifact_path(job_id, name, jobs_root)
    if isinstance(payload, BaseModel):
        text = payload.model_dump_json(indent=2)
    else:
        text = json.dumps(payload, ensure_ascii=False, indent=2)
    path.write_text(text, encoding="utf-8")
    return path


def guarded_destination(path: Path, jobs_root: Path) -> Path:
    """Accept a path only when it stays inside the jobs root and outside regulatory stores."""
    resolved = path.resolve()
    root = jobs_root.resolve()
    if resolved != root and root not in resolved.parents:
        raise UnsafePath(f"Job path {resolved} is outside the jobs root.")
    for forbidden in _forbidden_roots():
        if resolved == forbidden or forbidden in resolved.parents:
            raise UnsafePath(f"Job path {resolved} is inside a regulatory store.")
    return resolved


def mark_processing(job: ReviewJob, jobs_root: Path | None = None) -> ReviewJob:
    """Record that pipeline execution has started."""
    if job.status != JobStatus.UPLOADED:
        raise JobStateError(f"Job {job.job_id} cannot be run from status {job.status.value}.")
    return _transition(job, JobStatus.PROCESSING, jobs_root, processing_started_at=_timestamp())


def mark_completed(job: ReviewJob, jobs_root: Path | None = None) -> ReviewJob:
    """Record a finished assessment. This is not a compliance verdict."""
    return _transition(job, JobStatus.COMPLETED, jobs_root, finished_at=_timestamp())


def mark_failed(job: ReviewJob, error: BaseException, jobs_root: Path | None = None) -> ReviewJob:
    """Record a pipeline failure and keep the exception message."""
    return _transition(
        job,
        JobStatus.FAILED,
        jobs_root,
        finished_at=_timestamp(),
        error_type=type(error).__name__,
        error_message=str(error),
    )


def _transition(job: ReviewJob, status: JobStatus, jobs_root: Path | None, **changes) -> ReviewJob:
    updated = job.model_copy(update={
        "status": status,
        "status_history": [*job.status_history, status],
        **changes,
    })
    _save_job(updated, _prepare_root(jobs_root))
    return updated


def _save_job(job: ReviewJob, jobs_root: Path) -> None:
    path = guarded_destination(job_directory(job.job_id, jobs_root) / "job.json", jobs_root)
    path.write_text(job.model_dump_json(indent=2), encoding="utf-8")


def _job_json_path(job_id: str, jobs_root: Path) -> Path:
    return job_directory(job_id, jobs_root) / "job.json"


def _prepare_root(jobs_root: Path | None) -> Path:
    root = Path(jobs_root) if jobs_root is not None else default_jobs_root()
    resolved = guarded_destination(root, root)
    resolved.mkdir(parents=True, exist_ok=True)
    return resolved


def _forbidden_roots() -> list[Path]:
    data = project_root() / "data"
    return [(data / name).resolve() for name in _FORBIDDEN_DIRECTORIES]


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat()
