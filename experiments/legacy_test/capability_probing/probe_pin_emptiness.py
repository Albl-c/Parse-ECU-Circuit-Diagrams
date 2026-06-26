"""能力探针 #1：空 pin vs 非空 pin 判别能力

目标：搞清楚之前 X304 误识别（凭空多出 4 个 pin）的根因到底是
  (a) 模型把不存在的 pin 当成存在 —— "幻觉出 pin"
  (b) 模型把空 pin（物理存在但无外部接线）当成有线 pin —— "空 pin 误判有线"

prompt 故意拆成三个子问题、刻意不给 schema/不给编号规则/不给示例，
最大程度暴露模型在 pin 边界与空线判别上的原始能力。

GT 备忘（来自 sigle_interface/ground_truth/8_(2024-020) MD90 P-Fit
Wiring_Value 1_A9.left_4.json）：X304 实际接线 pin 仅有 5、6、7、8
（5_6 → primary light, 7 → Hygiene, 8 → secondary）。
本探针不在 prompt 里塞 GT，只在判分备忘里参考。

用法:
    python -m capability_probing.probe_pin_emptiness
结果写入 capability_probing/results/pin_emptiness_<run_id>.json
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from l2_tester.api_client import QwenVisionAPI  # noqa: E402

IMAGE_PATH = (
    ROOT / "pdf_processor" / "cropped_image" / "image"
    / "8_(2024-020) MD90 P-Fit Wiring_Value 1_A9.png"
)
RESULTS_DIR = Path(__file__).resolve().parent / "results"
CONNECTOR = "X304"

# 仅供人工对照，不进 prompt
GT_NOTES = {
    "connector": CONNECTOR,
    "wired_pins_from_gt": ["5", "6", "7", "8"],
    "wired_pins_meaning": "ground_truth 里出现过的 pin（即一定有外部接线）",
    "unknown_pins": "1/2/3/4 是否物理存在、是否为空，需靠探针回答确认",
}

PROBE_PROMPT = f"""这是一张 ECU 接线图。请聚焦 DCU 上标号为 {CONNECTOR} 的连接器。

请按顺序回答下面 3 个问题，每个问题单独一段，不要混在一起：

问题 1：{CONNECTOR} 这个连接器在图上**物理存在多少个 pin**？
请把你**实际看到的、印在图上的 pin 编号**全部列出来（按图上印的原文，例如 `1, 2, 3` 或 `5, 6, 7, 8`）。
不要套用任何编号规则，只读图。

问题 2：上面列出的每一个 pin，**是否有外部接线从该 pin 引出**？
请用表格回答，两列：`pin编号` | `有线/无线`。
"有线" = 你能从该 pin 的黄色标签处看到一根连线延伸到 ECU 外部；
"无线" = 该 pin 物理存在但没有任何外部连线。

问题 3：你判断"有线/无线"的依据是什么？说一下你怎么区分这两种情况，
以及哪些 pin 你不太确定。
"""


def main() -> None:
    if not IMAGE_PATH.exists():
        raise SystemExit(f"图像不存在: {IMAGE_PATH}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = RESULTS_DIR / f"pin_emptiness_{run_id}.json"

    print(f"[probe] image       = {IMAGE_PATH.name}")
    print(f"[probe] connector   = {CONNECTOR}")
    print(f"[probe] GT 已知有线 = {GT_NOTES['wired_pins_from_gt']}")
    print(f"[probe] result file = {out_path}")
    print("-" * 60)

    client = QwenVisionAPI()
    api_response = client.analyze_image(
        image_path=IMAGE_PATH,
        prompt=PROBE_PROMPT,
        stream=True,
    )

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
        print(f"[probe] reasoning 长度: {len(reasoning_text)} 字符")

    out_path.write_text(
        json.dumps(
            {
                "run_id": run_id,
                "image": IMAGE_PATH.name,
                "connector": CONNECTOR,
                "gt_notes": GT_NOTES,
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


if __name__ == "__main__":
    main()
