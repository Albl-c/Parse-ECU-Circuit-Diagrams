#!/usr/bin/env python3
"""L2 链路一键入口。

用法：
  python main.py                                  # 全流程
  python main.py --stage convert                  # 只跑 PDF→PNG
  python main.py --stage test --prompt v1         # 只跑 L2 批量测试
  python main.py --stage analyze                  # 只跑分析（取最新 result JSON）
"""
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent


def stage_convert():
    print(">>> 阶段: PDF → PNG")
    return subprocess.call([sys.executable, str(ROOT / "pdf_processor" / "convert_archived.py")])


def stage_test(prompt_version: str):
    print(f">>> 阶段: L2 批量测试 (prompt={prompt_version})")
    return subprocess.call([sys.executable, "-m", "l2_tester.runner", "--prompt", prompt_version])


def _latest_result() -> Path | None:
    files = sorted((ROOT / "result").glob("results_*.json"))
    return files[-1] if files else None


def stage_analyze():
    import json
    print(">>> 阶段: 结果分析")
    latest = _latest_result()
    if latest is None:
        print("未找到 result/results_*.json，先跑 --stage test")
        return 2
    print(f"  使用最新结果: {latest.name}")
    rc1 = subprocess.call([sys.executable, "-m", "analysis.summarizer", str(latest)])
    rc2 = subprocess.call([sys.executable, "-m", "analysis.visualizer", str(latest)])
    rc3 = subprocess.call([sys.executable, "-m", "analysis.json_to_dsv", str(latest)])

    # 仅 v2 结果追加 markdown 表渲染
    rc4 = 0
    try:
        recs = json.loads(latest.read_text(encoding="utf-8"))
        first_pv = (recs[0].get("prompt_version") if isinstance(recs, list) and recs else None)
    except Exception as e:
        print(f"  读取 prompt_version 失败，跳过 json_to_md: {e}")
        first_pv = None
    if first_pv == "v2":
        print("  检测到 v2 结果，追加 json_to_md")
        rc4 = subprocess.call([sys.executable, "-m", "analysis.json_to_md", str(latest)])
    else:
        print(f"  prompt_version={first_pv!r}，跳过 json_to_md")

    return rc1 or rc2 or rc3 or rc4


def main():
    parser = argparse.ArgumentParser(description="L2 链路一键入口")
    parser.add_argument("--stage", choices=["convert", "test", "analyze", "all"],
                        default="all")
    parser.add_argument("--prompt", default="v1")
    args = parser.parse_args()

    if args.stage in ("convert", "all"):
        rc = stage_convert()
        if rc and args.stage != "all":
            sys.exit(rc)

    if args.stage in ("test", "all"):
        rc = stage_test(args.prompt)
        if rc and args.stage != "all":
            sys.exit(rc)

    if args.stage in ("analyze", "all"):
        rc = stage_analyze()
        if rc and args.stage != "all":
            sys.exit(rc)


if __name__ == "__main__":
    main()
