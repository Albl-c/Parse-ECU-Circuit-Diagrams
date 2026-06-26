"""包 l2_tester.runner:跑完后把产物挪到 result/<version>/<run_id>/raw.json + runner.log。

新增:
  - 全局锁 result/.running(内容 = <version>/<run_id>)
  - 单图循环 + status.json 写入,供前端轮询进度

stdout 同时打到终端和 runner.log。
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from config import settings
from l2_tester import runner as l2_runner

from loop import paths


LOCK_PATH = settings.TEST_RESULTS_DIR / ".running"


class _Tee:
    """同时写多个流的极简 tee。"""

    def __init__(self, *streams):
        self._streams = streams

    def write(self, data):
        for s in self._streams:
            s.write(data)
            s.flush()

    def flush(self):
        for s in self._streams:
            s.flush()


def parse_image_range(spec: str | None, all_images: list[Path]) -> list[Path]:
    """把 '1-5' / '3' / '1,3,5' / None 或文件名子串解析成 PDF 路径列表。

    切到 PDF 后文件名不再是 N_ 前缀，--only 支持两种语法：
      - 数字 / 区间 / 逗号：按 all_images 列表中的 1-based 序号挑选
      - 任意字符串：按文件名/路径子串匹配（大小写不敏感）
    None / 空 → 返回 all_images。
    """
    if not spec:
        return list(all_images)
    ordered = list(all_images)
    selected: list[Path] = []
    missing: list[str] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if part.isdigit() or (
            "-" in part and all(seg.strip().isdigit() for seg in part.split("-", 1))
        ):
            if "-" in part:
                lo_s, hi_s = part.split("-", 1)
                lo, hi = int(lo_s), int(hi_s)
                if lo > hi:
                    raise ValueError(f"--only 范围非法 {part!r}: 起点 > 终点")
                idxs = list(range(lo, hi + 1))
            else:
                idxs = [int(part)]
            for idx in idxs:
                if 1 <= idx <= len(ordered):
                    selected.append(ordered[idx - 1])
                else:
                    missing.append(str(idx))
        else:
            needle = part.lower()
            matches = [p for p in ordered
                       if needle in p.name.lower() or needle in str(p).lower()]
            if not matches:
                missing.append(part)
            else:
                selected.extend(matches)
    if missing:
        raise FileNotFoundError(f"--only 找不到对应 PDF: {missing}")
    return sorted(set(selected))


def _status_path(version: str, run_id: str) -> Path:
    return paths.run_dir(version, run_id) / "status.json"


def _write_status(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def _acquire_lock(version: str, run_id: str) -> None:
    """O_EXCL 创建锁文件;失败抛 RuntimeError 并附带占用方信息。"""
    LOCK_PATH.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        holder = LOCK_PATH.read_text(encoding="utf-8").strip() if LOCK_PATH.exists() else "?"
        raise RuntimeError(f"已有 run 在跑: {holder}") from None
    try:
        os.write(fd, f"{version}/{run_id}".encode("utf-8"))
    finally:
        os.close(fd)


def _release_lock() -> None:
    try:
        LOCK_PATH.unlink()
    except FileNotFoundError:
        pass


def run_round(
    version: str,
    only: str | None = None,
) -> tuple[str, Path]:
    """跑一轮 L2 推理(单图循环 + status.json + 锁)。

    `only` 是字符串(如 "1-5" / "3" / "1,3,5" / None),由 parse_image_range 解析。
    返回 (run_id, raw_path)。
    """
    pdf_root = settings.PDFS_DIR
    all_imgs = l2_runner.collect_images(image=None, directory=pdf_root)
    images = parse_image_range(only, all_imgs)

    run_id = paths.new_run_id()
    rd = paths.run_dir(version, run_id)
    rd.mkdir(parents=True, exist_ok=True)
    status_path = _status_path(version, run_id)
    log_file = paths.log_path(version, run_id)

    _acquire_lock(version, run_id)
    started_at = time.time()
    try:
        # 初始 status
        status = {
            "version": version,
            "run_id": run_id,
            "state": "running",
            "image_range": only or "",
            "images": [
                {"name": p.name, "state": "pending"} for p in images
            ],
            "done": 0,
            "total": len(images),
            "current": images[0].name if images else None,
            "started_at": started_at,
            "error": None,
            "refine_error": None,
        }
        _write_status(status_path, status)

        raw_parts: list[dict] = []  # 累计每张图的 record,跑完写整体 raw.json
        original_stdout = sys.stdout
        try:
            with log_file.open("w", encoding="utf-8") as logf:
                sys.stdout = _Tee(original_stdout, logf)
                for i, img in enumerate(images):
                    status["current"] = img.name
                    status["images"][i]["state"] = "running"
                    status["images"][i]["started_at"] = time.time()
                    _write_status(status_path, status)

                    produced_path: Path | None = None
                    try:
                        produced = l2_runner.run([img], version)
                        produced_path = Path(produced)
                        # l2_runner.run 写到 result/results_<v>_<ts>.json,读回它的 list-of-dict 拼回 raw_parts
                        rec_list = json.loads(produced_path.read_text(encoding="utf-8"))
                        raw_parts.extend(rec_list if isinstance(rec_list, list) else [rec_list])

                        rec = rec_list[0] if isinstance(rec_list, list) and rec_list else {}
                        status["images"][i]["state"] = "done"
                        status["images"][i]["elapsed"] = float(rec.get("elapsed", 0) or 0)
                    except Exception as e:
                        status["images"][i]["state"] = "error"
                        status["images"][i]["error"] = str(e)
                        # 单图失败不中断整批
                    finally:
                        if produced_path is not None:
                            produced_path.unlink(missing_ok=True)  # 临时文件清掉,JSON 解析失败也清
                    status["done"] = i + 1
                    _write_status(status_path, status)
        finally:
            sys.stdout = original_stdout

        # 写整体 raw.json(沿用 l2_tester runner list-of-dict 结构)
        target = paths.raw_path(version, run_id)
        target.write_text(json.dumps(raw_parts, ensure_ascii=False, indent=2), encoding="utf-8")

        status["state"] = "done"
        status["current"] = None
        _write_status(status_path, status)
    finally:
        _release_lock()

    print(f"[loop.run] raw → {target}")
    print(f"[loop.run] log → {log_file}")
    return run_id, target
