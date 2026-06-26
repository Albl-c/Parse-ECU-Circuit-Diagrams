"""Shared dataclasses for the DCU pin agent pipeline."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, Optional


EndpointKind = Literal["pin", "non_wire", "dead_end", "none"]


@dataclass
class Endpoint:
    """BFS terminus on the PDF vector layer."""
    kind: EndpointKind
    pin_id: Optional[int]
    xy: Optional[tuple[float, float]]
    path_length_pt: float


@dataclass
class PinTask:
    """One pin to process, produced by L0 discovery."""
    pdf_stem: str
    interface: str
    connector: str
    pin_rect_pdf: tuple[float, float, float, float]
    anchor_xy_pdf: tuple[float, float]
    pin_label_text: Optional[str]
    l0_warnings: list[str] = field(default_factory=list)
    # ecu_keyword: registry key matched in L0 (∈ ECU_KEYWORDS, e.g. "DCU", "PuMu").
    # ecu_display: schematic display text incl. spec bracket (e.g. "PuMu (36W)"),
    # surfaced via controller / l4_persist as the output's `ecu_type`.
    # Defaults are back-compat for tests/callers predating multi-ECU L0.
    ecu_keyword: str = "DCU"
    ecu_display: str = "DCU"


@dataclass
class L1Result:
    """Output of L1 deterministic baseline for a single pin."""
    device_type: Optional[str]
    terminal: Optional[str]
    confidence: Optional[str]
    endpoint: Endpoint
    start_degree: int
    crop_path: Optional[Path]
    opus_error: Optional[str] = None

    @property
    def metrics(self) -> dict[str, Any]:
        return {
            "start_degree": self.start_degree,
            "endpoint_kind": self.endpoint.kind,
            "endpoint_xy": list(self.endpoint.xy) if self.endpoint.xy else None,
            "path_length_pt": self.endpoint.path_length_pt,
            "opus_confidence": self.confidence,
        }


@dataclass
class Verdict:
    """Final decision for a pin. source ∈ {l1, l3, l1_on_budget_fallback, budget_fallback, l0_empty}."""
    source: str
    connected: bool
    device_type: Optional[str]
    reason: Optional[str] = None


@dataclass
class Context:
    """Runtime context shared with rules and tools."""
    pdf_path: Path
    png_path: Optional[Path]
    out_dir: Path
    pdf_stem: str
    page: Any
    png_img: Any = None
    scale_png_per_pt: float = 1.0
    client: Any = None
    cache: dict = field(default_factory=dict)


@dataclass
class PipelineResult:
    pdf_stem: str
    interfaces: list[dict[str, str]]
    error: Optional[str] = None
    # "probe" 正常走 L0/probe；"legacy_fallback" 整 PDF 因 probe 失败回退到
    # legacy；"legacy" 显式设 L0_MODE=legacy。l4_persist 与 run.py 据此打标。
    l0_mode: str = "probe"


from typing import Protocol, runtime_checkable


@runtime_checkable
class ProgressReporter(Protocol):
    """run_pipeline 内部进度回调；API 层注入实现，CLI 路径传 None."""

    def on_stage(self, stage: str) -> None: ...
    def on_pin_start(self, pin_id: str) -> None: ...
    def on_pin_done(self, pin_id: str, ok: bool) -> None: ...
    def on_warning(self, warning: dict) -> None: ...
