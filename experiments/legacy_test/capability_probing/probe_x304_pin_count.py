"""能力探针 #2：X304 pin 总数 / 有线 pin / 各 pin 接到何处

针对 X304 连接器，问 3 个递进问题：
1. X304 一共有几个 pin
2. 从上往下分别为 pin1, pin2, ... 哪几个 pin 有外部接线
3. 每个有接线的 pin 分别接到哪个外部设备

prompt 简洁、不带 schema、不带任何先验规则提示。同一探针可在多张图上
跑（CLI --image 切换），方便对比模型在不同图源下对同一接口的识别一致性。

用法:
    python -m capability_probing.probe_x304_pin_count \
        --image "9_Illumination.png"
    python -m capability_probing.probe_x304_pin_count \
        --image "8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.png"

结果写入 capability_probing/results/x304_pin_count.<image_stem>.<run_id>.json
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

IMAGE_DIR = ROOT / "pdf_processor" / "cropped_image" / "image"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
CONNECTOR = "X304"

PROBE_PROMPT = f"""这是一张 ECU 接线图。请聚焦 DCU 上标号为 {CONNECTOR} 的连接器。

请按顺序回答下面 3 个问题，每问单独一段，不要混在一起：

问题 1：{CONNECTOR} 这个连接器**一共有几个 pin**？
提示：忽略 ×N 这类标记，请直接数图上实际可见的 pin 数量。
只给一个整数答案，并简单说明你是怎么数出来的。

问题 2：约定**从上往下**依次为 pin1, pin2, pin3, ...（按 pin 在图上的物理位置编号，
不要使用图上印的数字编号）。请列出**哪几个 pin 有外部接线**（pin 上有一根线
延伸到 ECU 外部，连到某个外部设备）。
用表格回答，两列：`pin编号` | `有线/无线`。

问题 3：对于问题 2 中**有接线**的每个 pin，分别接到了哪个外部设备？
用表格回答，两列：`pin编号` | `外部设备`（设备名按图中文字原样写，
含电气规格括号内容，如 `Hygiene icon light (350mA, 1W)`）。
"""


def run_probe(image_path: Path, optimize: bool = True) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    tag = "raw" if not optimize else "opt"
    out_path = RESULTS_DIR / f"x304_pin_count.{image_path.stem}.{tag}.{run_id}.json"

    print(f"[probe] image       = {image_path.name}")
    print(f"[probe] connector   = {CONNECTOR}")
    print(f"[probe] optimize    = {optimize}（False=原图直送，不 resize 不转 JPEG）")
    print(f"[probe] result file = {out_path}")
    print("-" * 60)

    client = QwenVisionAPI()
    api_response = client.analyze_image(
        image_path=image_path,
        prompt=PROBE_PROMPT,
        stream=True,
        optimize=optimize,
    )
    raw_text = client.extract_response_text(api_response) or ""
    # reasoning_content 在 response.choices[0].message.reasoning_content
    reasoning_text = ""
    try:
        reasoning_text = (
            api_response["response"]["choices"][0]["message"].get("reasoning_content") or ""
        )
    except (KeyError, IndexError, TypeError):
        reasoning_text = ""

    print()
    print("=" * 60)
    print("模型响应原文：")
    print("=" * 60)
    print(raw_text or "[空响应]")
    print("=" * 60)
    if reasoning_text:
        print(f"[probe] reasoning 长度: {len(reasoning_text)} 字符")

    out_path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "image": image_path.name,
                "connector": CONNECTOR,
                "optimize": optimize,
                "prompt": PROBE_PROMPT,
                "response_text": raw_text,
                "reasoning_text": reasoning_text,
                "api_success": api_response.get("success", False),
                "api_error": api_response.get("error"),
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"\n[probe] 已保存到 {out_path}")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--image",
        required=True,
        help="pdf_processor/cropped_image/image/ 下的 png 文件名",
    )
    parser.add_argument(
        "--no-optimize",
        action="store_true",
        help="跳过客户端 resize/JPEG 转码，原图直送（依赖 api_client 的 mime 动态选择）",
    )
    args = parser.parse_args()

    image_path = IMAGE_DIR / args.image
    if not image_path.exists():
        raise SystemExit(f"图像不存在: {image_path}")

    run_probe(image_path, optimize=not args.no_optimize)


if __name__ == "__main__":
    main()
