"""E2E：需要真凭证 + 自带 PDF，CI 不跑。手动：
  cd <repo-root>
  export DCU_RUN_E2E=1
  export DCU_E2E_PDF=/abs/path/to/your.pdf
  export ANTHROPIC_AUTH_TOKEN=...
  export ANTHROPIC_BASE_URL=...
  # 假设 Redis 已起在 localhost:6379 (否则 export DCU_REDIS_URL=...)
  python -m pytest tests/backend/e2e/ -v -s

需同时满足 DCU_RUN_E2E=1 / 真 ANTHROPIC 凭证 / DCU_E2E_PDF 指向可读 PDF
/ 本地 Redis 可达。任一缺失自动 skip，避免误触发 900s 真实抽取。
"""
import os
import time
import pytest
from fastapi.testclient import TestClient


def _e2e_pdf_ready() -> bool:
    p = os.environ.get("DCU_E2E_PDF", "")
    return bool(p) and os.path.isfile(p)


def _redis_alive() -> bool:
    try:
        import redis as redis_pkg
        url = os.environ.get("DCU_REDIS_URL", "redis://localhost:6379/0")
        redis_pkg.Redis.from_url(url).ping()
        return True
    except Exception:
        return False


@pytest.mark.skipif(
    not os.environ.get("DCU_RUN_E2E")
    or not os.environ.get("ANTHROPIC_AUTH_TOKEN")
    or not _e2e_pdf_ready()
    or not _redis_alive(),
    reason="需 DCU_RUN_E2E=1 + 真 ANTHROPIC 凭证 + DCU_E2E_PDF 指向可读 PDF"
           " + 本地 Redis（localhost:6379 或 DCU_REDIS_URL）",
)
def test_real_pdf_end_to_end():
    from backend.main import create_app
    pdf_path = os.environ["DCU_E2E_PDF"]
    app = create_app()
    with TestClient(app) as c:
        with open(pdf_path, "rb") as f:
            r = c.post("/extract", files={"file": ("gt.pdf", f,
                                                    "application/pdf")})
        assert r.status_code == 202
        job_id = r.json()["job_id"]

        deadline = time.time() + 900
        while time.time() < deadline:
            j = c.get(f"/jobs/{job_id}").json()
            print(j["status"], j.get("stage"), j.get("progress"))
            if j["status"] in ("done", "failed"):
                break
            time.sleep(3)

        assert j["status"] == "done", j.get("error")
        result = c.get(f"/jobs/{job_id}/result").json()
        assert len(result["interfaces"]) > 0
        assert result["_meta"]["job_id"] == job_id
