"""对单张图像执行 L2 流程，记录各阶段耗时并保存结果到 result/time_2/。

迁移自 run_l2_time.py，只改了三处：
  1. import 路径
  2. analyzer 改为 L2Analyzer，prompt 由 prompts.loader 提供
  3. 默认图像路径维持不变
"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from config import settings
from l2_tester.api_client import QwenVisionAPI
from l2_tester.analyzer import L2Analyzer
from prompts.loader import load_prompt


IMAGE_PATH = Path(
    "/home/chenxinyu/cl/test/pdf_processor/output_images/"
    "(2024-020) MD90 P-Fit Wiring_Value 2_Ozonizer_A2_page_1_dpi300.png"
)
OUTPUT_DIR = ROOT / "result" / "time_2"


def run():
    assert IMAGE_PATH.exists(), f"图像不存在: {IMAGE_PATH}"
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    api = QwenVisionAPI()
    prompt = load_prompt("v1")
    analyzer = L2Analyzer(api_client=api, prompt=prompt)

    timings = {}
    t_total_start = time.time()

    # 1) 图像优化 + Base64 编码
    t0 = time.time()
    image_b64 = api.encode_image(IMAGE_PATH, optimize=settings.OPTIMIZE_IMAGE)
    timings["encode_image_s"] = time.time() - t0

    # 2) test_image（含 API 请求 + JSON 解析 + 校验）
    t0 = time.time()
    result = analyzer.test_image(IMAGE_PATH)
    timings["test_image_s"] = time.time() - t0

    timings["total_s"] = time.time() - t_total_start

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = OUTPUT_DIR / f"profile_{ts}.json"
    payload = {
        "image": IMAGE_PATH.name,
        "prompt_version": "v1",
        "timings": timings,
        "overall_success": result["overall_success"],
        "validation_error": result.get("validation_error"),
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    print(f"\n保存到: {out}")


if __name__ == "__main__":
    run()
