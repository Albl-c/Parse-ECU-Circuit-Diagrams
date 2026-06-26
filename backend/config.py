from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    anthropic_auth_token: str
    anthropic_base_url: str
    polarion_username: str | None
    polarion_token: str | None
    redis_url: str
    pdf_concurrency: int
    pin_concurrency: int
    queue_max: int
    job_ttl_days: int
    stuck_timeout_s: int
    max_pdf_mb: int
    batch_max: int
    startup_grace_s: int
    log_level: str


def _load_env_file() -> None:
    """Load key=value pairs from a `.env` file into os.environ.

    Path is DCU_ENV_FILE if set, else the repo-root `.env`. Existing
    environment variables win (setdefault), so monkeypatch / CI / systemd
    EnvironmentFile still override the file. Missing file is a silent no-op.
    """
    path_str = os.environ.get("DCU_ENV_FILE")
    path = Path(path_str) if path_str \
        else Path(__file__).resolve().parent.parent / ".env"
    if not path.is_file():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, val = line.partition("=")
        if not sep:
            continue
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
            val = val[1:-1]
        if not key:
            continue
        os.environ.setdefault(key, val)


def _required(name: str) -> str:
    v = os.environ.get(name)
    if not v:
        raise RuntimeError(f"环境变量 {name} 未设置")
    return v


def _int(name: str, default: int) -> int:
    v = os.environ.get(name, str(default))
    try:
        return int(v)
    except ValueError:
        raise RuntimeError(f"环境变量 {name}={v!r} 不是合法整数")


def load_settings() -> Settings:
    _load_env_file()
    return Settings(
        anthropic_auth_token=_required("ANTHROPIC_AUTH_TOKEN"),
        anthropic_base_url=_required("ANTHROPIC_BASE_URL"),
        polarion_username=os.environ.get("POLARION_USERNAME"),
        polarion_token=os.environ.get("POLARION_TOKEN"),
        redis_url=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
        pdf_concurrency=_int("DCU_PDF_CONCURRENCY", 3),
        pin_concurrency=_int("DCU_PIN_CONCURRENCY", 4),
        queue_max=_int("DCU_QUEUE_MAX", 30),
        job_ttl_days=_int("DCU_JOB_TTL_DAYS", 7),
        stuck_timeout_s=_int("DCU_STUCK_TIMEOUT_S", 1500),
        max_pdf_mb=_int("DCU_MAX_PDF_MB", 50),
        batch_max=_int("DCU_BATCH_MAX", 10),
        startup_grace_s=_int("DCU_STARTUP_GRACE_S", 30),
        log_level=os.environ.get("DCU_LOG_LEVEL", "info"),
    )
