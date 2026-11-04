"""HTTP boundary for upload, status, result, and workbook download."""

from fastapi.testclient import TestClient

from modules.review_app.api import create_app


def _client(tmp_path):
    return TestClient(create_app(tmp_path))


def test_text_upload_is_rejected_without_a_job(tmp_path):
    client = _client(tmp_path)
    response = client.post("/jobs", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert response.status_code == 400
    assert list(tmp_path.iterdir()) == []
    assert "verified_provisions" not in response.text
    assert "curated_legal" not in response.text
    assert "curated_rule_packets" not in response.text


def test_unknown_job_is_not_found(tmp_path):
    client = _client(tmp_path)
    missing = "a" * 32
    assert client.get(f"/jobs/{missing}").status_code == 404
    assert client.post(f"/jobs/{missing}/run").status_code == 404
    assert client.get(f"/jobs/{missing}/workbook").status_code == 404


def test_uploaded_job_has_no_result_or_workbook_yet(tmp_path):
    client = _client(tmp_path)
    created = client.post("/jobs", files={"file": ("label.pdf", b"%PDF-1.4 not really", "application/pdf")})
    assert created.status_code == 201
    job_id = created.json()["job_id"]
    assert created.json()["status"] == "uploaded"
    assert "verified_provisions" not in created.text
    status = client.get(f"/jobs/{job_id}")
    assert status.status_code == 200
    assert status.json()["status"] == "uploaded"
    assert client.get(f"/jobs/{job_id}/result").status_code == 409
    assert client.get(f"/jobs/{job_id}/workbook").status_code == 404


def test_failed_run_keeps_the_error_and_rejects_another_run(tmp_path):
    client = _client(tmp_path)
    created = client.post("/jobs", files={"file": ("broken.pdf", b"not a pdf", "application/pdf")})
    job_id = created.json()["job_id"]
    failed = client.post(f"/jobs/{job_id}/run")
    assert failed.status_code == 200
    body = failed.json()
    assert body["status"] == "failed"
    assert body["status_history"] == ["uploaded", "processing", "failed"]
    assert body["error_type"] == "LabelExtractionError"
    assert body["error_message"]
    assert "verified_provisions" not in failed.text
    assert "curated_rule_packets" not in failed.text
    assert client.get(f"/jobs/{job_id}/result").status_code == 409
    assert client.get(f"/jobs/{job_id}/workbook").status_code == 404
    assert client.post(f"/jobs/{job_id}/run").status_code == 409
