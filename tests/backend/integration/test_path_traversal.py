from pathlib import Path
from unittest.mock import patch
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://x")
    monkeypatch.setenv("POLARION_USERNAME", "u")
    monkeypatch.setenv("POLARION_TOKEN", "t")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_PNG_DIR", str(tmp_path / "png"))

    # 拦住 run_job，不真跑 pipeline
    monkeypatch.setattr("backend.job_runner.run_job",
                        lambda *a, **kw: None)

    import fakeredis
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch("backend.main.redis_pkg.Redis.from_url",
               return_value=fake):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def test_extract_path_traversal_rejected(app_client):
    files = {"file": ("../../../evil.pdf", b"%PDF-1.4\n%fake\n",
                       "application/pdf")}
    r = app_client.post("/extract", files=files)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    j = app_client.get(f"/jobs/{job_id}").json()
    assert "/" not in j["pdf_filename"] and "\\" not in j["pdf_filename"]
    assert j["pdf_filename"] == "evil.pdf"
    pdf_path = Path(j["pdf_path"])
    assert pdf_path.name == "evil.pdf"
    assert ".." not in pdf_path.parts
    # 必须落在 upload_root/<slug>/ 下
    slug = j["slug"]
    assert slug in pdf_path.parts
    assert pdf_path.exists()


def test_extract_dotdot_only_filename_falls_back(app_client):
    # filename 仅 ".." → basename 仍是 ".."，应 fallback "upload.pdf"
    files = {"file": ("..", b"%PDF-1.4\n%fake\n", "application/pdf")}
    r = app_client.post("/extract", files=files)
    assert r.status_code == 202, r.text
    job_id = r.json()["job_id"]
    j = app_client.get(f"/jobs/{job_id}").json()
    assert j["pdf_filename"] == "upload.pdf"
    assert Path(j["pdf_path"]).name == "upload.pdf"
