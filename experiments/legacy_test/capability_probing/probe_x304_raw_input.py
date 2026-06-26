"""能力探针 #3：原图直送 · X304 pin 计数 / 接线 / 外设

完全覆盖客户端 + 服务端两道压缩，把裁剪 PNG 的**原始像素**直接喂给模型，
用来对照 probe_x304_pin_count.py 的「压缩链路」对 pin 识别一致性的影响。

覆盖项：
  1. 客户端：调用 analyze_image(optimize=False)
       → 不走 optimize_image()（不 LANCZOS 缩长边到 3200，不 PNG→JPEG q95），
         读 PNG 原字节 base64 直送，MIME 用 image/png。
  2. 服务端：临时把 settings.MAX_PIXELS 提到 >= 图片实际像素
       → payload 里的 image_url.max_pixels 跟着抬高，
         服务端不会再按 8MP 阀门做一次降采样。
       退出前还原，避免影响其他在跑的进程导入同一 settings。

问题与 probe_x304_pin_count.py 完全一致（pin 总数 / 物理顺序有线 pin / 各 pin 接到何处）。

用法：
    python -m capability_probing.probe_x304_raw_input \
        --image "8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.png"
    python -m capability_probing.probe_x304_raw_input \
        --image "9_Illumination.png" --connector X305

结果写入 capability_probing/results/x304_raw.<image_stem>.<run_id>.json
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from l2_tester.api_client import QwenVisionAPI  # noqa: E402

IMAGE_DIR = ROOT / "pdf_processor" / "cropped_image" / "image"
RESULTS_DIR = Path(__file__).resolve().parent / "results"
DEFAULT_CONNECTOR = "X304"


def build_prompt(connector: str) -> str:
    return f"""这是一张 ECU 接线图。请聚焦 DCU 上标号为 {connector} 的连接器。

请按顺序回答下面 3 个问题，每问单独一段。

问题 1：{connector} 这个连接器**一共有几个黄色箭头形状的 pin**？
提示：只数图上实际可见的黄色箭头，忽略任何 ×N / *N 文字标记。
只给一个整数答案。

问题 2（视觉原子描述，不做判断）：
约定从上往下依次为 pin1, pin2, ..., pin{{N}}（N 由问题 1 决定）。

请对**每一个** pin **逐一描述视觉内容**——具体描述「黄色箭头正左方紧贴位置」
（约箭头长度 1-2 倍距离内）所呈现的图像。

**重要约束**：
- 只描述你实际看到的像素与几何形状。
- **不要**输出"有线/无线"、"已连接/未连接"这类判断词。
- **不要**参考连接器名字（{connector}）、标签（Illumination *4、LED+/LED-）或任何文字。
- **不要**做"成对接线"、"4 路对称展开"之类的拓扑推断。
- 哪怕你觉得多个 pin"看起来都一样"，也必须**逐 pin 各写一条**。

每个 pin 用下列 3 个标签之一分类，并写 1 句"我看到了什么"：
- `H` —— 黄色箭头尖端有一根**横向**黑色细线段向**左侧水平延伸**，
       这根线段最终穿出图中央那块蓝色背景区域、抵达画面左半部空白区。
- `V` —— 黄色箭头紧贴的是一条**竖直**的黑色线段（即蓝色背景区域的左边框本身），
       **除此之外没有任何横向线段从箭头伸出**。
- `O` —— 既不像 H 也不像 V，原样描述你看到的内容。

用表格回答，三列：`pin编号` | `标签(H/V/O)` | `1 句视觉描述`。

问题 3：仅对问题 2 中标签为 `H` 的 pin，沿那根横向黑线一路向左追到画面左半部，
该线最终连到哪个具名设备？请用图中文字原样回写（含括号内电气规格，
如 `Hygiene icon light (350mA, 1W)`）。
对于标签为 `V` 或 `O` 的 pin，**不要**列入此表。

用表格回答，两列：`pin编号` | `外部设备`。
"""


def run_probe(image_path: Path, connector: str) -> Path:
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = RESULTS_DIR / f"x304_raw.{image_path.stem}.{run_id}.json"

    # 读图实际像素 → 决定 MAX_PIXELS 临时值
    with Image.open(image_path) as im:
        w, h = im.size
    actual_pixels = w * h
    file_kb = image_path.stat().st_size / 1024

    original_max_pixels = settings.MAX_PIXELS
    original_optimize = settings.OPTIMIZE_IMAGE
    # 服务端阀门：抬到至少 = 图片像素数，避免触发服务端降采样
    bumped_max_pixels = max(original_max_pixels, actual_pixels)
    settings.MAX_PIXELS = bumped_max_pixels
    settings.OPTIMIZE_IMAGE = False  # 双保险：万一下游有别的代码读这个开关

    prompt = build_prompt(connector)

    print(f"[probe-raw] image          = {image_path.name}")
    print(f"[probe-raw] size           = {w}x{h} = {actual_pixels/1_000_000:.2f}MP, {file_kb:.0f}KB")
    print(f"[probe-raw] connector      = {connector}")
    print(f"[probe-raw] client opt     = False（原 PNG 字节直送，不 resize 不转 JPEG）")
    print(f"[probe-raw] MAX_PIXELS     = {original_max_pixels} → {bumped_max_pixels}（临时）")
    print(f"[probe-raw] result file    = {out_path}")
    print("-" * 60)

    try:
        client = QwenVisionAPI()
        api_response = client.analyze_image(
            image_path=image_path,
            prompt=prompt,
            stream=True,
            optimize=False,  # 客户端压缩通道关闭
        )
    finally:
        # 还原 settings，避免污染同进程内其他调用
        settings.MAX_PIXELS = original_max_pixels
        settings.OPTIMIZE_IMAGE = original_optimize

    raw_text = client.extract_response_text(api_response) or ""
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
        print(f"[probe-raw] reasoning 长度: {len(reasoning_text)} 字符")

    out_path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "image": image_path.name,
                "image_size": {"width": w, "height": h, "pixels": actual_pixels,
                               "file_kb": round(file_kb, 1)},
                "connector": connector,
                "bypass": {
                    "client_optimize": False,
                    "max_pixels_original": original_max_pixels,
                    "max_pixels_used": bumped_max_pixels,
                },
                "prompt": prompt,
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
    print(f"\n[probe-raw] 已保存到 {out_path}")
    return out_path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--image",
        required=True,
        help="pdf_processor/cropped_image/image/ 下的 png 文件名",
    )
    parser.add_argument(
        "--connector",
        default=DEFAULT_CONNECTOR,
        help=f"聚焦的连接器编号（默认 {DEFAULT_CONNECTOR}）",
    )
    args = parser.parse_args()

    image_path = IMAGE_DIR / args.image
    if not image_path.exists():
        raise SystemExit(f"图像不存在: {image_path}")

    run_probe(image_path, args.connector)


if __name__ == "__main__":
    main()
