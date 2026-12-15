from labelguard.pipeline import analyze_pdf
from labelguard.schemas import CategoryProposal, ExtractedLabel
from datetime import datetime

from labelguard.web.app import report_filename, wants_vision


class _Client:
    def resolve(self, preferred, *, need_vision):
        return preferred, ""


def test_each_download_name_includes_the_job_and_time():
    moment = datetime(2026, 11, 9, 18, 9, 0)
    first = report_filename("Prime Sea Buckthorn", "abc12345ffff", moment)
    second = report_filename("Prime Sea Buckthorn", "def67890ffff", moment)
    assert first != second
    assert first.startswith("Prime_Sea_Buckthorn_abc12345_20261109_180900")
    assert first.endswith("_compliance_review.xlsx")


def _one_page_pdf() -> bytes:
    import pymupdf

    document = pymupdf.open()
    page = document.new_page()
    page.insert_text((72, 72), "Sample label")
    payload = document.tobytes()
    document.close()
    return payload


def test_a_truncated_pdf_is_rejected_before_a_review_starts(monkeypatch):
    monkeypatch.setattr("labelguard.web.app._require_store", lambda: None)
    from fastapi.testclient import TestClient
    from labelguard.web.app import app

    client = TestClient(app)
    response = client.post(
        "/api/jobs",
        files={"file": ("label.pdf", b"%PDF", "application/pdf")},
        data={"product_name": "Sample", "use_vision": "false", "category": ""},
    )
    assert response.status_code == 400
    assert "not a readable PDF" in response.json()["detail"]


def test_an_upload_sends_the_typed_product_name_as_the_hint(monkeypatch):
    import threading

    started = {}
    real_thread = threading.Thread

    class StartedThread(real_thread):
        def __init__(self, group=None, target=None, name=None, args=(), kwargs=None, *, daemon=None):
            if getattr(target, "__name__", "") == "_run":
                started["args"] = args
                started["started"] = True
                target = None
                args = ()
            super().__init__(group, target, name, args, kwargs, daemon=daemon)

    monkeypatch.setattr("labelguard.web.app.threading.Thread", StartedThread)
    monkeypatch.setattr("labelguard.web.app._require_store", lambda: None)
    from fastapi.testclient import TestClient
    from labelguard.web.app import app

    client = TestClient(app)
    response = client.post(
        "/api/jobs",
        files={"file": ("Fibre  New Jar.pdf", _one_page_pdf(), "application/pdf")},
        data={"product_name": "Fibre", "use_vision": "false", "category": ""},
    )
    assert response.status_code == 200
    assert started["started"] is True
    assert started["args"][4] is False
    assert started["args"][5] == "Fibre"


def test_vision_words_are_recognised():
    assert wants_vision("true")
    assert wants_vision("1")
    assert not wants_vision("false")
    assert not wants_vision("0")
    assert not wants_vision("")


def test_a_box_reader_label_is_used_and_the_builtin_reader_is_not(tmp_path, monkeypatch):
    seen = {"extract": 0}

    def extract(*args, **kwargs):
        seen["extract"] += 1
        return ExtractedLabel(product_name="Builtin", page_count=1)

    monkeypatch.setattr(
        "labelguard.reader_pipeline.read_label",
        lambda pdf, job_dir: ExtractedLabel(product_name="PRIME SEA BUCKTHORN", page_count=1),
    )
    monkeypatch.setattr("labelguard.pipeline.extract_label", extract)
    monkeypatch.setattr(
        "labelguard.pipeline.detect_category",
        lambda label: CategoryProposal("health_supplement", 0.9, "matched"),
    )
    monkeypatch.setattr("labelguard.pipeline.load_store", lambda path=None: [])
    monkeypatch.setattr("labelguard.pipeline.run_checks", lambda label, category: [])
    monkeypatch.setattr(
        "labelguard.pipeline.build_findings",
        lambda *args, **kwargs: ([], "", []),
    )
    monkeypatch.setattr("labelguard.pipeline.write_workbook", lambda path, summary, label=None: path)
    result = analyze_pdf(
        tmp_path / "label.pdf",
        job_dir=tmp_path / "job",
        on_status=lambda stage, message: None,
        category="health_supplement",
        client=_Client(),
        use_vision=True,
    )
    assert result.label.product_name == "PRIME SEA BUCKTHORN"
    assert seen["extract"] == 0


def test_skipping_vision_does_not_call_the_page_model(tmp_path, monkeypatch):
    seen = {}

    def extract(pdf, job_dir, on_status, client=None, vision_model=None):
        seen["client"] = client
        seen["vision_model"] = vision_model
        return ExtractedLabel(product_name="Example", page_count=1)

    monkeypatch.setattr("labelguard.pipeline.extract_label", extract)
    monkeypatch.setattr(
        "labelguard.pipeline.detect_category",
        lambda label: CategoryProposal("health_supplement", 0.9, "matched"),
    )
    monkeypatch.setattr("labelguard.pipeline.load_store", lambda path=None: [])
    monkeypatch.setattr("labelguard.pipeline.run_checks", lambda label, category: [])
    monkeypatch.setattr(
        "labelguard.pipeline.build_findings",
        lambda *args, **kwargs: ([], "", []),
    )
    monkeypatch.setattr("labelguard.pipeline.write_workbook", lambda path, summary, label=None: path)

    analyze_pdf(
        tmp_path / "label.pdf",
        job_dir=tmp_path / "job",
        on_status=lambda stage, message: None,
        category="health_supplement",
        client=_Client(),
        use_vision=False,
    )
    assert seen["client"] is None
    assert seen["vision_model"] is None


def test_vision_stays_on_unless_the_toggle_is_off(tmp_path, monkeypatch):
    seen = {}

    def extract(pdf, job_dir, on_status, client=None, vision_model=None):
        seen["client"] = client
        seen["vision_model"] = vision_model
        return ExtractedLabel(product_name="Example", page_count=1)

    monkeypatch.setattr("labelguard.pipeline.extract_label", extract)
    monkeypatch.setattr(
        "labelguard.pipeline.detect_category",
        lambda label: CategoryProposal("health_supplement", 0.9, "matched"),
    )
    monkeypatch.setattr("labelguard.pipeline.load_store", lambda path=None: [])
    monkeypatch.setattr("labelguard.pipeline.run_checks", lambda label, category: [])
    monkeypatch.setattr(
        "labelguard.pipeline.build_findings",
        lambda *args, **kwargs: ([], "", []),
    )
    monkeypatch.setattr("labelguard.pipeline.write_workbook", lambda path, summary, label=None: path)
    client = _Client()
    analyze_pdf(
        tmp_path / "label.pdf",
        job_dir=tmp_path / "job",
        on_status=lambda stage, message: None,
        category="health_supplement",
        client=client,
    )
    assert seen["client"] is client
    assert seen["vision_model"] == "qwen2.5vl:3b-q4_K_M"
