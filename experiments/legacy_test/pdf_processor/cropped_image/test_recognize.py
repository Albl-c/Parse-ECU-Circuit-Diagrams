"""对裁剪后的图片跑一次识别，看模型输出。

用法（需要在 venv 里跑）：
    cd /home/chenxinyu/cl/test
    source venv/bin/activate
    python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png
    python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --prompt v9

    # 切换后端（默认 qwen，等价于不传 --backend）
    python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --backend claude
    python pdf_processor/cropped_image/test_recognize.py --backend claude --model claude-opus-4-7

不传 --prompt 默认用最新版本（按 vN 中 N 的数值最大）。
图名是 image/ 下的 png 文件名（crop.py 跑完落在 image/）。
不传图名则跑 image/ 下所有 *.png。
结果 sidecar (.result.json) 落到 output/<backend>/，两个后端互不覆盖。
"""
from __future__ import annotations
import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

# 让 import 找到项目根
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from l2_tester.api_client import QwenVisionAPI, ClaudeAPI   # noqa: E402
from l2_tester.analyzer import L2Analyzer               # noqa: E402
from prompts.loader import load_prompt, list_versions   # noqa: E402
from config import settings                              # noqa: E402

HERE = Path(__file__).parent
IMAGE_DIR = HERE / "image"            # 裁块源图（crop.py 的产物）
MASKED_IMAGE_DIR = HERE / "image_masked"  # 遮挡后裁块图（mask.py 的产物，--masked 时用）
SPEC_DIR = HERE / "mask_specs"        # 遮挡坐标 JSON（sidecar 回写时记一下用了哪份）
# OUTPUT_DIR 改为 run_one 内按 backend 算：HERE / "output" / backend


def _version_key(v: str) -> tuple[int, int]:
    """(major, minor) 二元元组；v11 → (11, 0), v11.1 → (11, 1)，非法 → (-1, -1)。
    用于排序，v12 > v11.9 > v11.1 > v11.0(==v11) > v10。"""
    m = re.match(r"v(\d+)(?:\.(\d+))?$", v)
    if not m:
        return (-1, -1)
    return (int(m.group(1)), int(m.group(2) or 0))


def build_client(backend: str, model: str | None):
    """按 backend 实例化 client；model=None 时各自走 settings 默认值。"""
    if backend == "qwen":
        return QwenVisionAPI(model=model)
    if backend == "claude":
        return ClaudeAPI(model=model)
    raise ValueError(f"未知 backend: {backend!r}（支持: qwen, claude）")


def latest_prompt_version() -> str:
    """按 (major, minor) 元组最大挑（避开 'v9' > 'v10' 的字典序坑），且必须存在 prompt.md。"""
    vs = [v for v in list_versions() if (ROOT / "prompts" / v / "prompt.md").exists()]
    if not vs:
        raise RuntimeError("没找到任何含 prompt.md 的 prompts/vN/")
    return max(vs, key=_version_key)


def run_one(img_path: Path, version: str, prompt_text: str,
            client, backend: str, masked: bool = False) -> None:
    src_tag = "masked" if masked else "raw"
    print(f"\n=== {img_path.name}  (prompt={version}, source={src_tag}, "
          f"backend={backend}, model={client.model}) ===")
    analyzer = L2Analyzer(api_client=client, prompt=prompt_text, prompt_version=version)
    r = analyzer.test_image(img_path)

    print(f"  耗时: {r.get('elapsed_time')}s")
    print(f"  api_success: {r.get('api_success')}   "
          f"json_valid: {r.get('json_valid')}   "
          f"structure_valid: {r.get('structure_valid')}   "
          f"overall_success: {r.get('overall_success')}")
    if r.get("api_error"):
        print(f"  api_error: {r['api_error']}")
    if r.get("validation_error"):
        print(f"  validation_error: {r['validation_error']}")

    parsed = r.get("parsed_data")
    if parsed is None:
        raw = r.get("raw_response") or ""
        print("  [无 parsed_data] 原始响应前 1500 字：")
        print(raw[:1500] if isinstance(raw, str) else raw)
    else:
        interfaces = parsed.get("interfaces") if isinstance(parsed, dict) else None
        if isinstance(interfaces, list):
            print(f"  解析出 interfaces: {len(interfaces)} 条")
        print(json.dumps(parsed, ensure_ascii=False, indent=2))

    # 落 sidecar JSON 到 output/<backend>/，供前端 /crops 页面读
    out_dir = HERE / "output" / backend
    out_dir.mkdir(parents=True, exist_ok=True)
    sidecar = out_dir / (img_path.stem + ".result.json")
    spec_path = SPEC_DIR / (img_path.stem + ".json") if masked else None
    payload = {
        "image": img_path.name,
        "prompt_version": version,
        "backend": backend,
        "model": client.model,
        "ran_at": datetime.now().isoformat(timespec="seconds"),
        "elapsed_seconds": r.get("elapsed_time"),
        "api_success": r.get("api_success"),
        "json_valid": r.get("json_valid"),
        "structure_valid": r.get("structure_valid"),
        "overall_success": r.get("overall_success"),
        "api_error": r.get("api_error"),
        "validation_error": r.get("validation_error"),
        "parsed_data": parsed,
        "raw_response": r.get("raw_response"),
        "reasoning": r.get("reasoning"),
        "image_source": "masked" if masked else "raw",
        "mask_spec": (str(spec_path.relative_to(ROOT))
                      if spec_path and spec_path.exists() else None),
    }
    sidecar.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  → 结果已存: {sidecar.name}")


def _build_parser() -> argparse.ArgumentParser:
    """模块级 parser 构造（便于单测）。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("image", nargs="?", help="本目录下的 png 文件名；不传则跑本目录所有 *.png")
    ap.add_argument("--prompt", default=None, help="prompts/vN 版本号；默认用最新版")
    ap.add_argument("--masked", action="store_true",
                    help="从 image_masked/ 读图（mask.py 的产物），不加默认读 image/")
    ap.add_argument("--backend", choices=["qwen", "claude"], default="qwen",
                    help="选择调用哪个 API 客户端（默认 qwen，保持向后兼容）")
    ap.add_argument("--model", default=None,
                    help="透传给 client 的模型 id；不传则用 settings.QWEN_MODEL / CLAUDE_MODEL")
    return ap


def main() -> None:
    args = _build_parser().parse_args()

    version = args.prompt or latest_prompt_version()
    client = build_client(args.backend, args.model)
    print(f"使用 prompt 版本: {version}  backend={args.backend}  "
          f"model={client.model}  source={'masked' if args.masked else 'raw'}")
    prompt_text = load_prompt(version)

    src_dir = MASKED_IMAGE_DIR if args.masked else IMAGE_DIR
    if args.image:
        targets = [src_dir / args.image]
    else:
        targets = sorted(p for p in src_dir.glob("*.png")) if src_dir.exists() else []

    if not targets:
        hint = "" if not args.masked else "（--masked 模式：先跑 `python pdf_processor/cropped_image/mask.py <name>`）"
        print(f"{src_dir} 没找到 .png {hint}")
        return

    for p in targets:
        if not p.exists():
            print(f"[跳过] {p} 不存在")
            continue
        run_one(p, version, prompt_text, client, args.backend, masked=args.masked)


if __name__ == "__main__":
    main()
