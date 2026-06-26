"""E2E：需要真凭证，CI 不跑。手动：
  cd /home/chenxinyu/cl
  export DCU_RUN_E2E=1
  export ANTHROPIC_AUTH_TOKEN=...
  export ANTHROPIC_BASE_URL=...
  # 假设 Redis 已起在 localhost:6379
  python -m pytest backend/tests/e2e/ -v -s

需显式置 DCU_RUN_E2E=1 才跑：dev shell 常驻 ANTHROPIC_AUTH_TOKEN + 本地
Redis，单凭这两项就跑会在默认套件里触发 900s 真实抽取并失败。
"""
import os
import time
from pathlib import Path
import pytest
from fastapi.testclient import TestClient


GT_PDF = str(
    Path(__file__).resolve().parents[3]
    / "data" / "inputs" / "pdf" / "gt"
    / "1_03-90_slot_in_wiring_MD_AV1_FD_BO_A3.pdf"
)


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
    or not _redis_alive(),
    reason="需 DCU_RUN_E2E=1 + 真 ANTHROPIC 凭证 + 本地 Redis"
           "（localhost:6379 或 DCU_REDIS_URL）",
)
def test_real_pdf_end_to_end():
    from backend.main import create_app
    app = create_app()
    with TestClient(app) as c:
        with open(GT_PDF, "rb") as f:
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
