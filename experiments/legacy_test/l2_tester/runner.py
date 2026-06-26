"""L2 批量测试入口。

默认递归遍历 pdfs/**/*.pdf 跑 L2（Claude Opus 4.7），输出汇总 JSON 到 result/。
CLI：
  python -m l2_tester.runner                    # 默认 pdfs/，prompt=v1
  python -m l2_tester.runner --prompt v2
  python -m l2_tester.runner --image PATH       # 单份 PDF（参数名保留兼容）
  python -m l2_tester.runner --dir DIR          # 自定义 PDF 目录
"""
import argparse
import json
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from config import settings
from l2_tester.api_client import ClaudeAPI
from l2_tester.analyzer import L2Analyzer
from prompts.loader import load_prompt

L2_TIMEOUT = 300


def _fmt(t):
    return f"{t:.1f}s" if isinstance(t, (int, float)) else "N/A"


def collect_images(image: Path | None, directory: Path) -> list[Path]:
    """收集待测 PDF（变量名保留 image 是历史包袱，实际是 PDF 路径列表）。"""
    if image is not None:
        if not image.exists():
            raise FileNotFoundError(f"PDF 不存在: {image}")
        return [image]
    if not directory.exists():
        raise FileNotFoundError(f"目录不存在: {directory}")
    pdfs = sorted(directory.rglob("*.pdf"))
    if not pdfs:
        raise RuntimeError(f"目录中未找到 PDF: {directory}")
    return pdfs


def run(images: list[Path], prompt_version: str) -> Path:
    prompt = load_prompt(prompt_version)
    analyzer = L2Analyzer(api_client=ClaudeAPI(timeout=L2_TIMEOUT),
                          prompt=prompt, prompt_version=prompt_version)

    print(f"共 {len(images)} 张图像待测，prompt={prompt_version}, timeout={L2_TIMEOUT}s\n")
    for i, p in enumerate(images, 1):
        print(f"  {i}. {p.name}")
    sys.stdout.flush()

    all_results = []
    t0 = time.time()

    for idx, img in enumerate(images, 1):
        print(f"\n{'='*80}\n[{idx}/{len(images)}] {img.name}\n{'='*80}", flush=True)
        try:
            r = analyzer.test_image(img)
        except Exception as e:
            r = {'overall_success': False, 'api_error': str(e),
                 'elapsed_time': None, 'parsed_data': None, 'validation_error': None,
                 'level': 'level2', 'api_success': False, 'raw_response': None,
                 'json_valid': False, 'structure_valid': False}
        rec = {
            'image': img.name,
            'image_path': str(img),
            'prompt_version': prompt_version,
            'overall_success': r['overall_success'],
            'elapsed': r.get('elapsed_time'),
            'api_error': r.get('api_error'),
            'validation_error': r.get('validation_error'),
            'parsed_data': r.get('parsed_data'),
            'raw': r,
        }
        all_results.append(rec)
        ic = (len(r['parsed_data'].get('interfaces', []))
              if r.get('parsed_data') else 0)
        print(f"  L2: {'✅' if rec['overall_success'] else '❌'} "
              f"耗时={_fmt(rec['elapsed'])}, 接口数={ic}, "
              f"err={rec['validation_error'] or rec['api_error']}", flush=True)
        if idx < len(images):
            time.sleep(settings.REQUEST_INTERVAL)

    elapsed = time.time() - t0
    ok = sum(r['overall_success'] for r in all_results)
    print(f"\n{'='*80}\n通过率: {ok}/{len(all_results)}, 总耗时 {elapsed:.1f}s\n{'='*80}")

    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    out = settings.TEST_RESULTS_DIR / f"results_{prompt_version}_{ts}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(all_results, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f"完整结果: {out}\n", flush=True)
    return out


def main():
    parser = argparse.ArgumentParser(description="L2 批量测试（Claude + PDF）")
    parser.add_argument("--prompt", default="v1", help="prompts/ 下的版本目录名")
    parser.add_argument("--image", type=Path, default=None, help="单份 PDF 路径")
    parser.add_argument("--dir", type=Path,
                        default=settings.PDFS_DIR,
                        help="PDF 目录（默认 pdfs/，递归扫 *.pdf）")
    args = parser.parse_args()

    images = collect_images(args.image, args.dir)
    run(images, args.prompt)


if __name__ == "__main__":
    main()
