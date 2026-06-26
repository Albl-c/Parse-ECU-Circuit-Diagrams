"""L2 测试结果可视化：成功/失败柱状图 + 失败原因饼图。"""
import json
import sys
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from config import settings
from analysis.summarizer import summarize


def plot_success_bar(results: list[dict], out_path: Path):
    names = [r["image"][:30] for r in results]
    status = [1 if r.get("overall_success") else 0 for r in results]
    fig, ax = plt.subplots(figsize=(max(8, len(results)*0.5), 4))
    colors = ['#4CAF50' if s else '#F44336' for s in status]
    ax.bar(range(len(names)), status, color=colors)
    ax.set_xticks(range(len(names)))
    ax.set_xticklabels(names, rotation=60, ha='right', fontsize=8)
    ax.set_ylim(0, 1.2)
    ax.set_ylabel("Success (1) / Fail (0)")
    ax.set_title(f"L2 per-image status ({sum(status)}/{len(status)} passed)")
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)


def plot_failure_pie(summary: dict, out_path: Path):
    failures = summary.get("failures", {})
    if not failures:
        return None
    fig, ax = plt.subplots(figsize=(5, 5))
    ax.pie(failures.values(), labels=failures.keys(), autopct="%1.0f%%")
    ax.set_title("L2 failure type distribution")
    fig.tight_layout()
    fig.savefig(out_path, dpi=120)
    plt.close(fig)
    return out_path


def main():
    if len(sys.argv) < 2:
        print("用法: python -m analysis.visualizer <results_json>")
        sys.exit(2)
    p = Path(sys.argv[1])
    data = json.loads(p.read_text(encoding="utf-8"))
    summary = summarize(data)
    settings.CHARTS_DIR.mkdir(parents=True, exist_ok=True)
    stem = p.stem
    bar = settings.CHARTS_DIR / f"{stem}_bar.png"
    pie = settings.CHARTS_DIR / f"{stem}_pie.png"
    plot_success_bar(data, bar)
    plot_failure_pie(summary, pie)
    print(f"图表已生成: {bar}")
    if pie.exists():
        print(f"            {pie}")


if __name__ == "__main__":
    main()
