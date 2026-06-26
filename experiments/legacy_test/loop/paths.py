"""目录/路径工具：result/<version>/<run_id>/{raw,eval,runner.log}.json"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from config import settings

RESULT_ROOT: Path = settings.TEST_RESULTS_DIR


def version_dir(version: str) -> Path:
    return RESULT_ROOT / version


def run_dir(version: str, run_id: str) -> Path:
    return version_dir(version) / run_id


def raw_path(version: str, run_id: str) -> Path:
    return run_dir(version, run_id) / "raw.json"


def eval_path(version: str, run_id: str) -> Path:
    return run_dir(version, run_id) / "eval.json"


def log_path(version: str, run_id: str) -> Path:
    return run_dir(version, run_id) / "runner.log"


def list_runs(version: str) -> list[str]:
    """同 version 下所有 run_id，字典序升序（时间序）。目录不存在返回 []。"""
    vd = version_dir(version)
    if not vd.exists():
        return []
    return sorted(d.name for d in vd.iterdir() if d.is_dir())


def latest_run(version: str) -> str | None:
    runs = list_runs(version)
    return runs[-1] if runs else None


def new_run_id() -> str:
    return datetime.now().strftime("%Y%m%d_%H%M%S")
