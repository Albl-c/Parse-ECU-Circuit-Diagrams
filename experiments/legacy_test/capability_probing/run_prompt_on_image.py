"""
单图单 prompt 探针：拿任意 prompts/vN/prompt.md 跑任意一张图，不走 loop 框架。

用法:
  python -m capability_probing.run_prompt_on_image \\
      --prompt v6 \\
      --image pdf_processor/output_images/test5.png

输出会保存到 capability_probing/results/<image_stem>_<prompt>_<run_id>.json，
同时把模型原文打印到 stdout。

不做评分（这张图没有 GT），仅用来肉眼看模型输出。
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from l2_tester.api_client import QwenVisionAPI  # noqa: E402

RESULTS_DIR = Path(__file__).resolve().parent / "results"
PROMPTS_DIR = ROOT / "prompts"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", required=True, help="prompt 版本名，例如 v6")
    parser.add_argument("--image", required=True, help="图像路径（相对项目根或绝对）")
    args = parser.parse_args()

    prompt_path = PROMPTS_DIR / args.prompt / "prompt.md"
    if not prompt_path.exists():
        raise SystemExit(f"prompt 不存在: {prompt_path}")

    image_path = Path(args.image)
    if not image_path.is_absolute():
        image_path = ROOT / image_path
    if not image_path.exists():
        raise SystemExit(f"图像不存在: {image_path}")

    prompt_text = prompt_path.read_text(encoding="utf-8")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = RESULTS_DIR / f"{image_path.stem}_{args.prompt}_{run_id}.json"

    print(f"[probe] prompt   = {args.prompt} ({prompt_path})")
    print(f"[probe] image    = {image_path}")
    print(f"[probe] out      = {out_path}")
    print("-" * 60)

    client = QwenVisionAPI()
    api_response = client.analyze_image(
        image_path=image_path,
        prompt=prompt_text,
        stream=True,
    )
    raw_text = client.extract_response_text(api_response) or ""

    print()
    print("=" * 60)
    print("模型响应原文：")
    print("=" * 60)
    print(raw_text or "[空响应]")
    print("=" * 60)

    out_path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "prompt_version": args.prompt,
                "image": str(image_path),
                "response_text": raw_text,
                "api_success": api_response.get("success", False),
                "api_error": api_response.get("error"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\n[probe] 已保存到 {out_path}")


if __name__ == "__main__":
    main()
