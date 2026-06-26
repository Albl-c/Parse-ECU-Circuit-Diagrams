"""
能力探针：单接口聚焦测试。

目标：在当前图像精度（.env 决定）下，让模型只回答"DCU X305 (Heater) 接的外部设备 + pin"
两个问题，并允许模型反馈"还需要什么信息才能准确回答"。
不带任何 pin 编号规则、任务说明、示例，最大限度暴露模型原始能力与认知盲点。

GT（sample 1）:
  Interface: Heater
  Device_Type: Double Flap Heater (12V, 2W)
  Connector: X305_3_4

用法:
  python -m capability_probing.probe_x305_heater
结果会同时输出到 stdout 并保存到 capability_probing/results/。
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

# 让脚本能直接 `python capability_probing/probe_x305_heater.py` 运行
ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from l2_tester.api_client import QwenVisionAPI  # noqa: E402

IMAGE_PATH = ROOT / "pdf_processor" / "archived" / "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png"
RESULTS_DIR = Path(__file__).resolve().parent / "results"

# GT —— 仅用于判分参考，不会出现在 prompt 里
GT = {
    "device": "Double Flap Heater (12V, 2W)",
    "pins": "3_4",
}

PROBE_PROMPT = """这是一张 ECU 接线图。请聚焦 DCU 的 X305 连接器（功能组名 Heater）。

请回答两个问题：
1. X305 这个连接器接的外部设备是什么？（按图中文字原样写出，包含括号里的电气规格）
2. 这个外部设备占用 X305 的哪些 pin？（只写编号，如 `3` 或 `3_4`）

"""


def main() -> None:
    if not IMAGE_PATH.exists():
        raise SystemExit(f"图像不存在: {IMAGE_PATH}")

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = RESULTS_DIR / f"x305_heater_{run_id}.json"

    print(f"[probe] image       = {IMAGE_PATH.name}")
    print(f"[probe] GT device   = {GT['device']}")
    print(f"[probe] GT pins     = X305_{GT['pins']}")
    print(f"[probe] result file = {out_path}")
    print("-" * 60)

    client = QwenVisionAPI()
    api_response = client.analyze_image(
        image_path=IMAGE_PATH,
        prompt=PROBE_PROMPT,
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
                "image": IMAGE_PATH.name,
                "gt": GT,
                "prompt": PROBE_PROMPT,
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
