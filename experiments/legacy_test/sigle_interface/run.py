"""单接口追线实验入口（sigle_interface 实验目录的 CLI）。

用法（Claude + PDF）：
    python sigle_interface/run.py \\
        --pdf "MD70 P-fit/MD70 P_Fit Value PDF_A0.pdf" \\
        --side left --n 4 \\
        --interface "Ext. door sensor"

兼容旧用法（Qwen + PNG）：保留 --image / --masked 参数

仅做三件事：
1. 加载 sigle_interface/prompts/<version>/prompt.md，按 CLI 渲染占位符
2. 调 l2_tester.analyzer.L2Analyzer.test_image 跑单文件识别
   （L2Analyzer 的 prompt_version 字段同时绑定 schema 查表，
    本实验 schema 与主链路 v13 完全一致，所以传 "v13" 复用 schema；
    sidecar 自己另记 "single_v1" 作为实验身份）
3. 把结果落 sigle_interface/output/<file_stem>.<side>_<N>.result.json
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

from config import settings  # noqa: E402
from l2_tester.analyzer import L2Analyzer  # noqa: E402
from l2_tester.api_client import ClaudeAPI, QwenVisionAPI  # noqa: E402

PROMPTS_DIR = HERE / "prompts"
OUTPUT_DIR = HERE / "output"
IMAGE_DIR = ROOT / "pdf_processor" / "cropped_image" / "image"
MASKED_IMAGE_DIR = ROOT / "pdf_processor" / "cropped_image" / "image_masked"

SCHEMA_REUSE_VERSION = "v13"


def load_template(version: str) -> str:
    p = PROMPTS_DIR / version / "prompt.md"
    if not p.exists():
        raise FileNotFoundError(f"prompt 模板不存在: {p}")
    return p.read_text(encoding="utf-8")


def render(template: str, side: str, n: int, interface: str) -> str:
    side_zh = "左边线" if side == "left" else "下边线"
    return (template
            .replace("{SIDE}", side_zh)
            .replace("{N}", str(n))
            .replace("{INTERFACE}", interface))


def run_one(image_path: Path, version: str, side: str, n: int,
            interface: str, masked: bool, use_claude: bool) -> Path:
    prompt_text = render(load_template(version), side, n, interface)

    if use_claude:
        api_client = ClaudeAPI()
        model_name = getattr(settings, "CLAUDE_MODEL", None)
        source_tag = "pdf"
    else:
        api_client = QwenVisionAPI()
        model_name = getattr(settings, "QWEN_MODEL", None)
        source_tag = "masked" if masked else "raw"

    analyzer = L2Analyzer(
        api_client=api_client,
        prompt=prompt_text,
        prompt_version=SCHEMA_REUSE_VERSION,
    )
    r = analyzer.test_image(image_path)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    sidecar = OUTPUT_DIR / f"{image_path.stem}.{side}_{n}.result.json"
    payload = {
        "image": image_path.name,
        "image_source": source_tag,
        "side": side,
        "n": n,
        "interface_name": interface,
        "prompt_version": f"single_{version}",
        "model": model_name,
        "ran_at": datetime.now().isoformat(timespec="seconds"),
        "elapsed_seconds": r.get("elapsed_time"),
        "api_success": r.get("api_success"),
        "json_valid": r.get("json_valid"),
        "structure_valid": r.get("structure_valid"),
        "overall_success": r.get("overall_success"),
        "api_error": r.get("api_error"),
        "validation_error": r.get("validation_error"),
        "parsed_data": r.get("parsed_data"),
        "raw_response": r.get("raw_response"),
        "reasoning": r.get("reasoning"),
    }
    sidecar.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    print(f"[sigle_interface] sidecar: {sidecar}")
    print(f"[sigle_interface] overall_success={r.get('overall_success')} "
          f"json_valid={r.get('json_valid')} "
          f"structure_valid={r.get('structure_valid')}")
    parsed = r.get("parsed_data") or {}
    items = parsed.get("interfaces") or []
    print(f"[sigle_interface] interfaces 条数: {len(items)}")
    for i, item in enumerate(items, 1):
        print(f"  {i}. {item.get('connector')} -> {item.get('device_type')}")
    notes = parsed.get("notes") or ""
    if notes:
        print(f"[sigle_interface] notes: {notes}")
    reasoning = r.get("reasoning") or ""
    print(f"[sigle_interface] reasoning 长度: {len(reasoning)}")

    return sidecar


def main() -> None:
    ap = argparse.ArgumentParser(
        description="单接口追线实验：一次只追 ECU 一个接口（默认 Claude + PDF）"
    )
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--pdf",
                     help="pdfs/ 下的 PDF 相对路径（用 Claude API）")
    src.add_argument("--image",
                     help="pdf_processor/cropped_image/image/ 下的 png 文件名（用 Qwen API，兼容旧用法）")
    ap.add_argument("--side", choices=["left", "bottom"], required=True,
                    help="left=ECU 左边线，bottom=ECU 下边线")
    ap.add_argument("--n", type=int, required=True,
                    help="该边线上从上/从左数第几个接口（1-based，所有接口一起数）")
    ap.add_argument("--interface", required=True,
                    help="该接口的功能组名（如 'Illumination'）")
    ap.add_argument("--prompt", default="v1",
                    help="sigle_interface/prompts/<version> 目录名，默认 v1")
    ap.add_argument("--masked", action="store_true",
                    help="仅 --image 模式生效：读 image_masked/ 下同名遮挡图")
    args = ap.parse_args()

    if args.n < 1:
        ap.error("--n 必须 ≥ 1")

    if args.pdf:
        target = settings.PDFS_DIR / args.pdf
        if not target.exists():
            print(f"PDF 不存在: {target}", file=sys.stderr)
            sys.exit(3)
        run_one(target, args.prompt, args.side, args.n, args.interface,
                masked=False, use_claude=True)
    else:
        src_dir = MASKED_IMAGE_DIR if args.masked else IMAGE_DIR
        img = src_dir / args.image
        if not img.exists():
            print(f"图不存在: {img}", file=sys.stderr)
            sys.exit(3)
        run_one(img, args.prompt, args.side, args.n, args.interface,
                masked=args.masked, use_claude=False)


if __name__ == "__main__":
    main()
