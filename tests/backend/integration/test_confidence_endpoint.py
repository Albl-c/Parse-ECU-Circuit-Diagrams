"""GET /confidence — 200 reads baseline.json, 503 if not present."""
import json
from pathlib import Path
from unittest.mock import patch

import fakeredis
import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def app_client(monkeypatch, tmp_path):
    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "tk")
    monkeypatch.setenv("DCU_UPLOAD_ROOT", str(tmp_path / "u"))
    monkeypatch.setenv("DCU_OUT_ROOT", str(tmp_path / "o"))
    monkeypatch.setenv("DCU_REDIS_URL", "redis://fake")
    monkeypatch.setattr(
        "backend.job_runner.run_job", lambda *a, **kw: None
    )
    fake = fakeredis.FakeRedis(decode_responses=True)
    with patch(
        "backend.main.redis_pkg.Redis.from_url", return_value=fake
    ):
        from backend.main import create_app
        app = create_app()
        with TestClient(app) as c:
            yield c


def _write_sample_baseline(path: Path) -> dict:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "schema_version": "1",
        "baseline_run_id": "test-run",
        "n_pdfs": 1,
        "pdf_stems": ["1_x"],
        "generated_at": "2026-06-24T00:00:00",
        "ecu_confidence": [
            {"ecu": "DCU", "match": 9, "diff": 1, "missed": 0,
             "precision": 0.9, "strict": 0.9, "n_samples": 10}
        ],
    }
    path.write_text(json.dumps(payload, indent=2))
    return payload


def test_confidence_returns_baseline_when_present(app_client, tmp_path, monkeypatch):
    fake_baseline = tmp_path / "baseline.json"
    payload = _write_sample_baseline(fake_baseline)
    monkeypatch.setattr("backend.routes.BASELINE_PATH", fake_baseline)

    r = app_client.get("/confidence")
    assert r.status_code == 200
    assert r.json() == payload


def test_confidence_returns_503_when_missing(app_client, tmp_path, monkeypatch):
    missing = tmp_path / "nope.json"
    monkeypatch.setattr("backend.routes.BASELINE_PATH", missing)

    r = app_client.get("/confidence")
    assert r.status_code == 503
    assert "baseline" in r.json().get("detail", "").lower()
