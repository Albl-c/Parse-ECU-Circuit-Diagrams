"""L2 测试结果汇总器：读 result/results_*.json，输出成功率与失败类型分布。"""
import json
import sys
from pathlib import Path
from collections import Counter

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))


def summarize(results: list[dict]) -> dict:
    """输入 runner 写的 results 列表，输出汇总 dict。"""
    total = len(results)
    if total == 0:
        return {"total": 0}

    successful = sum(1 for r in results if r.get("overall_success"))
    failures = Counter()
    for r in results:
        if r.get("overall_success"):
            continue
        raw = r.get("raw", {})
        if not raw.get("api_success", True):
            failures["api_failure"] += 1
        elif not raw.get("json_valid", True):
            failures["json_parse_failure"] += 1
        elif not raw.get("structure_valid", True):
            failures["structure_failure"] += 1
        else:
            failures["other"] += 1

    elapsed_vals = [r["elapsed"] for r in results if isinstance(r.get("elapsed"), (int, float))]
    avg_elapsed = sum(elapsed_vals) / len(elapsed_vals) if elapsed_vals else None

    return {
        "total": total,
        "successful": successful,
        "success_rate": successful / total,
        "failures": dict(failures),
        "avg_elapsed_s": avg_elapsed,
        "prompt_versions": sorted({r.get("prompt_version") for r in results if r.get("prompt_version")}),
    }


def main():
    if len(sys.argv) < 2:
        print("用法: python -m analysis.summarizer <results_json>")
        sys.exit(2)
    p = Path(sys.argv[1])
    data = json.loads(p.read_text(encoding="utf-8"))
    s = summarize(data)
    print(json.dumps(s, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
