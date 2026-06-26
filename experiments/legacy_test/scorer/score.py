"""scorer 编排层：raw.json + meta.yaml + GT → eval.json。

负责字段重命名、加载 GT、调用 match.compare 算分、汇总 overall，最终把
spec §4.4 的 eval.json 写到磁盘。
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from prompts.loader import load_meta, PROMPTS_DIR
from scorer import match


def rename_keys(rows: list[dict], schema: dict) -> list[dict]:
    """把 raw 字段名按 schema (raw → canonical) 重命名为 canonical 列名。

    未在 schema 中的字段会被丢弃；schema 中但 row 缺失的字段写空串，方便后续匹配。
    """
    out: list[dict] = []
    for r in rows:
        new: dict = {}
        for raw_k, canon_k in schema.items():
            new[canon_k] = r.get(raw_k, "")
        # 确保 5 个 canonical 字段都在（即使 schema 漏了某个）
        for f in match.CANONICAL_FIELDS:
            new.setdefault(f, "")
        out.append(new)
    return out


def _prompt_sha(version: str) -> str:
    """读 prompt.md 前 1024 字节算 sha1，作为追溯标识。"""
    p = PROMPTS_DIR / version / "prompt.md"
    if not p.exists():
        return ""
    data = p.read_bytes()[:1024]
    return hashlib.sha1(data).hexdigest()


def _resolve_sheet_id(image: str) -> str | None:
    """从 image 文件名抽取前导数字 ID（约定 `{N}_*.png`）。"""
    m = re.match(r"^(\d+)[_\.]", image)
    return m.group(1) if m else None


def _load_gt(gt_dir: Path, sheet_id: str) -> list[dict]:
    """读 ground_truth/{sheet_id}.json 的 rows。文件不存在则返回空列表。"""
    p = gt_dir / f"{sheet_id}.json"
    if not p.exists():
        return []
    data = json.loads(p.read_text(encoding="utf-8"))
    return data.get("rows", [])


def score_run(
    raw_path: Path,
    gt_dir: Path,
    archived_dir: Path,
    version: str,
    run_id: str,
    out_path: Path,
) -> dict:
    """主入口。读 raw.json，对每张图算 P/R/F1，写 eval.json，并返回结果 dict。

    - `raw_path`：runner 产出的 list-of-dict
    - `gt_dir`：ground_truth/ 目录，按 `{N}.json` 找 GT
    - `archived_dir`：保留参数（spec 里 GT loader 用，scorer 不直接用）
    - `version`：prompt 版本号，用于读 meta.yaml + prompt.md sha
    - `run_id`：写入 eval.json 的标识
    - `out_path`：eval.json 输出路径
    """
    meta = load_meta(version)
    schema = meta.get("output_schema") or {}
    norm_opts = meta.get("normalize") or {}

    raw_items = json.loads(Path(raw_path).read_text(encoding="utf-8"))

    images_out: list[dict] = []
    total_tp = total_fp = total_fn = 0

    for item in raw_items:
        image = item.get("image", "")
        elapsed = item.get("elapsed")
        success = item.get("overall_success", False)
        parsed = item.get("parsed_data") or {}
        notes = parsed.get("notes", "") if isinstance(parsed, dict) else ""
        raw_rows = parsed.get("interfaces", []) if isinstance(parsed, dict) else []

        predicted = rename_keys(raw_rows, schema)

        sheet_id = _resolve_sheet_id(image)
        gt_rows = _load_gt(gt_dir, sheet_id) if sheet_id else []

        cmp = match.compare(predicted, gt_rows, norm_opts)
        scores = cmp["scores"]
        total_tp += scores["tp"]
        total_fp += scores["fp"]
        total_fn += scores["fn"]

        images_out.append({
            "image": image,
            "elapsed": elapsed,
            "success": success,
            "scores": scores,
            "predicted_rows": predicted,
            "gt_rows": gt_rows,
            "diff": {
                "tp": cmp["tp"],
                "fp": cmp["fp"],
                "fn": cmp["fn"],
            },
            "notes": notes,
        })

    overall_p = total_tp / (total_tp + total_fp) if (total_tp + total_fp) > 0 else 0.0
    overall_r = total_tp / (total_tp + total_fn) if (total_tp + total_fn) > 0 else 0.0
    overall_f1 = (
        2 * overall_p * overall_r / (overall_p + overall_r)
        if (overall_p + overall_r) > 0
        else 0.0
    )

    result = {
        "prompt_version": version,
        "run_id": run_id,
        "prompt_sha": _prompt_sha(version),
        "n_images": len(raw_items),
        "overall": {
            "precision": overall_p,
            "recall": overall_r,
            "f1": overall_f1,
            "tp": total_tp,
            "fp": total_fp,
            "fn": total_fn,
        },
        "images": images_out,
    }

    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(result, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return result
