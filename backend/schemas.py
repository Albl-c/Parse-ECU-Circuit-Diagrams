from __future__ import annotations

from typing import Any, Optional
from pydantic import BaseModel, Field


class ExtractResponse(BaseModel):
    job_id: str
    slug: str
    status: str
    submitted_at: str
    poll_url: str


class JobProgress(BaseModel):
    pins_total: int = 0
    pins_done: int = 0
    current_pins: list[str] = Field(default_factory=list)


class JobError(BaseModel):
    code: str
    message: str
    retriable: bool
    hint: str = ""
    trace_id: Optional[str] = None
    occurred_at: Optional[str] = None


class JobView(BaseModel):
    job_id: str
    slug: str
    pdf_filename: Optional[str] = None
    status: str
    stage: Optional[str] = None
    progress: JobProgress = Field(default_factory=JobProgress)
    submitted_at: Optional[str] = None
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    elapsed_s: Optional[float] = None
    eta_s: Optional[float] = None
    warnings: list[dict] = Field(default_factory=list)
    error: Optional[JobError] = None
    result_url: Optional[str] = None


class ErrorEnvelope(BaseModel):
    error: JobError


class HealthResponse(BaseModel):
    status: str
    redis: str
    anthropic_env: str
    uptime_s: float
    jobs: dict[str, int]
    polarion: Optional[str] = "ok"


class IndexStatusResponse(BaseModel):
    cache_dir: str
    md_mtime: Optional[str] = None
    md_age_s: Optional[float] = None
    is_fresh: bool
    rows: Optional[int] = None
    format_version: Optional[int] = None
    in_memory_table_loaded: bool
    last_refresh_error: Optional[str] = None
    token_expires_in_days: Optional[int] = None
    token_expired: Optional[bool] = None


class RefreshResponse(BaseModel):
    status: str
    rows: int
    elapsed_s: float
    cache_dir: str
    refreshed_at: str


class BatchItemSubmitted(BaseModel):
    filename: str
    job_id: str
    slug: str
    poll_url: str


class BatchItemRejected(BaseModel):
    filename: str
    code: str
    message: str
    hint: str = ""


class BatchSummary(BaseModel):
    total: int
    submitted: int
    rejected: int


class BatchExtractResponse(BaseModel):
    submitted: list[BatchItemSubmitted] = Field(default_factory=list)
    rejected: list[BatchItemRejected] = Field(default_factory=list)
    summary: BatchSummary
