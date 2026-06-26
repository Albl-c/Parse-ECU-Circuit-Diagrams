from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path

import redis as redis_pkg
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from backend.config import load_settings
from backend.job_runner import (
    cleanup_disk, make_executor, reap_orphan_jobs, sweep_stuck_jobs,
)
from backend.routes import router
from backend.storage import JobStore


REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_UPLOAD_ROOT = REPO_ROOT / "data" / "inputs" / "pdf" / "uploads"
DEFAULT_OUT_ROOT = REPO_ROOT / "data" / "outputs" / "out" / "uploads"
DEFAULT_PNG_DIR = REPO_ROOT / "data" / "inputs" / "pdf" / "png"


def _client_factory(settings):
    def make():
        from anthropic import Anthropic
        return Anthropic(api_key=settings.anthropic_auth_token,
                          base_url=settings.anthropic_base_url)
    return make


def create_app() -> FastAPI:
    import os
    settings = load_settings()
    upload_root = Path(os.environ.get("DCU_UPLOAD_ROOT",
                                       str(DEFAULT_UPLOAD_ROOT)))
    out_root = Path(os.environ.get("DCU_OUT_ROOT", str(DEFAULT_OUT_ROOT)))
    png_dir = Path(os.environ.get("DCU_PNG_DIR", str(DEFAULT_PNG_DIR)))
    upload_root.mkdir(parents=True, exist_ok=True)
    out_root.mkdir(parents=True, exist_ok=True)
    png_dir.mkdir(parents=True, exist_ok=True)

    redis_client = redis_pkg.Redis.from_url(settings.redis_url,
                                             decode_responses=True)
    store = JobStore(redis_client,
                     ttl_seconds=settings.job_ttl_days * 86400)
    executor = make_executor(settings.pdf_concurrency)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        app.state.store = store
        app.state.executor = executor
        app.state.upload_root = upload_root
        app.state.out_root = out_root
        app.state.png_dir = png_dir
        app.state.client_factory = _client_factory(settings)
        app.state.started_at = time.time()

        n = reap_orphan_jobs(store)
        if n:
            logging.warning("reaped %d orphan jobs at startup", n)

        async def _watchdog():
            while True:
                await asyncio.sleep(60)
                try:
                    sweep_stuck_jobs(store, settings.stuck_timeout_s)
                except Exception:
                    logging.exception("watchdog sweep failed")

        async def _disk_cleanup():
            while True:
                await asyncio.sleep(3600)
                try:
                    cleanup_disk([upload_root, out_root],
                                 settings.job_ttl_days)
                except Exception:
                    logging.exception("disk cleanup failed")

        wd_task = asyncio.create_task(_watchdog())
        dc_task = asyncio.create_task(_disk_cleanup())
        try:
            yield
        finally:
            wd_task.cancel()
            dc_task.cancel()
            # wait=True：等 in-flight job 完成；线程池本身没有 timeout 参数，
            # 上层（systemd ExecStop / docker stop）应配 settings.startup_grace_s 秒的停机宽限。
            executor.shutdown(wait=True)

    app = FastAPI(title="DCU Wiring Extract API", lifespan=lifespan,
                  version="0.1.0")
    app.include_router(router)

    static_dir = Path(__file__).resolve().parent / "static"
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir)),
                  name="static")

        @app.get("/")
        def serve_index():
            from fastapi.responses import FileResponse
            return FileResponse(str(static_dir / "index.html"))

    return app
