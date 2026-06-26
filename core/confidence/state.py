"""ConfidenceState — module-level confidence baseline storage.

Pure dataclass + JSON save/load. No I/O during construction.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass(frozen=True)
class EcuConfidence:
    ecu: str            # "DCU" / "HEU/FC" / "HEU/RC" / "PuMu" / "MD90" / "IWS"
    match: int          # bucket=match 累计
    diff: int           # bucket=diff_value 累计
    missed: int         # bucket=test_missed 累计
    precision: float    # match / (match + diff)
    strict: float       # match / (match + diff + missed)
    n_samples: int      # = match + diff + missed


@dataclass(frozen=True)
class ConfidenceState:
    schema_version: str
    baseline_run_id: str
    n_pdfs: int
    pdf_stems: list[str]
    generated_at: str
    ecu_confidence: list[EcuConfidence]

    def save(self, path: Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": self.schema_version,
            "baseline_run_id": self.baseline_run_id,
            "n_pdfs": self.n_pdfs,
            "pdf_stems": list(self.pdf_stems),
            "generated_at": self.generated_at,
            "ecu_confidence": [asdict(e) for e in self.ecu_confidence],
        }
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False))

    @classmethod
    def load(cls, path: Path) -> "ConfidenceState":
        raw = json.loads(Path(path).read_text())
        return cls(
            schema_version=raw["schema_version"],
            baseline_run_id=raw["baseline_run_id"],
            n_pdfs=raw["n_pdfs"],
            pdf_stems=list(raw["pdf_stems"]),
            generated_at=raw["generated_at"],
            ecu_confidence=[EcuConfidence(**e) for e in raw["ecu_confidence"]],
        )
