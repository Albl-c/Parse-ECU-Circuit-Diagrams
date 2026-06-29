"""DCU 接线提取——单 PDF / 批量 PDF 运行入口.

================================================================================
快速命令（在仓库根下执行）
================================================================================

【前置】
    export ANTHROPIC_AUTH_TOKEN=<litellm key>
    export ANTHROPIC_BASE_URL=<litellm base url>
    # 可选：polarion index 回填用
    export POLARION_USERNAME=<polarion username>
    export POLARION_TOKEN=<polarion PAT>
    # 可选：覆盖默认 Polarion 代理与项目 ID
    export POLARION_PROXY_URL=<polarion proxy base url>
    export POLARION_PROJECT_ID=<polarion project id>

【1. 单张 PDF】
    python -m core.run single <pdf 路径> [--out 输出目录]
    # 例：
    python -m core.run single \\
        data/inputs/pdf/gt/<your-pdf>.pdf \\
        --out data/outputs/out/my_run

【2. 全部 PDF（默认拿 pdf/gt/）】
    python -m core.run all [--pdf-dir 目录] [--out 目录] \\
                                          [--concurrency N] [--force]
    # 例（默认 pdf/gt，并发 3，输出到 out/<时间戳>_e2e）：
    python -m core.run all

【3. 手动刷新 polarion index mapping】
    # 强制从 polarion 重新拉 CPM_DeviceIndexAssignment 并落盘到
    #   core/mapping/.cache/ 下的 md / parsed_index.json
    # 默认是 24h TTL 懒加载，下面这条用于"polarion 中途改了表，立即生效"
    python -m core.run refresh-index
    # 等价：python -m core.mapping refresh
    # 前置环境变量：POLARION_USERNAME / POLARION_TOKEN

【4. 在别处当函数调（上传 PDF 自动出 JSON）】
    from core.run import extract_pdf
    out_json = extract_pdf(
        pdf_path="/some/where/Foo.pdf",                # 输入 PDF
        out_dir=str(PKG_ROOT / "data" / "outputs" / "out" / "uploads"),  # 输出目录
    )
    # 返回值 out_json 是写好的 JSON 文件绝对路径

================================================================================
默认路径约定
================================================================================
    PDF 默认目录    : core/pdf/gt/
    PNG 缓存目录    : core/pdf/png/   (无则自动用 fitz zoom=3 渲染)
    输出根目录      : core/out/
    单张上传 PDF    : core/pdf/uploads/<idx>_<时间戳>/<原文件名>.pdf
    单张默认输出    : core/out/uploads/<idx>_<时间戳>/
                      └─ <pdf_stem>.json
                      └─ artifacts/<pdf_stem>/
                      └─ probe_cache/<pdf_stem>/
                      └─ trace/
                      (内部结构与 batch run 一致；idx = 已存在最大编号 + 1)
    批量默认输出    : core/out/run_<YYYYMMDD_HHMMSS>/
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

import fitz
from anthropic import Anthropic

from core.pipeline.controller import run_pipeline


# ----------------------- 路径约定 -----------------------
PKG_ROOT = Path(__file__).resolve().parents[1]       # wiring_extract/
DEFAULT_PDF_DIR = PKG_ROOT / "data" / "inputs" / "pdf" / "gt"
DEFAULT_PNG_DIR = PKG_ROOT / "data" / "inputs" / "pdf" / "png"
DEFAULT_OUT_ROOT = PKG_ROOT / "data" / "outputs" / "out"
DEFAULT_UPLOAD_PDF_ROOT = PKG_ROOT / "data" / "inputs" / "pdf" / "uploads"   # 每次上传一个 <idx>_<ts>/
DEFAULT_UPLOAD_OUT_ROOT = DEFAULT_OUT_ROOT / "uploads"    # 同名 <idx>_<ts>/ 装产物
RENDER_ZOOM = 3.0  # pipeline 默认 PNG 渲染倍率

_SLUG_RE = re.compile(r"^(\d+)_")


# ----------------------- 工具函数 -----------------------
def _client() -> Anthropic:
    """读环境变量构造 Anthropic client（走 litellm 代理）。"""
    try:
        return Anthropic(
            api_key=os.environ["ANTHROPIC_AUTH_TOKEN"],
            base_url=os.environ["ANTHROPIC_BASE_URL"],
        )
    except KeyError as e:
        raise RuntimeError(
            f"环境变量 {e.args[0]} 未设置，请先 export "
            "ANTHROPIC_AUTH_TOKEN / ANTHROPIC_BASE_URL"
        )


def _render_png(pdf_path: Path, png_path: Path, zoom: float = RENDER_ZOOM) -> None:
    """缺 PNG 时用 PyMuPDF 渲染第 0 页（约定 zoom=3.0，与 pipeline 一致）。"""
    png_path.parent.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(str(pdf_path))
    page = doc[0]
    mat = fitz.Matrix(zoom, zoom)
    pix = page.get_pixmap(matrix=mat, alpha=False)
    pix.save(str(png_path))
    doc.close()


def _max_idx_in(parent: Path) -> int:
    """扫一个父目录里所有 `<idx>_*` 子目录，返回最大 idx；空目录返回 0。"""
    if not parent.exists():
        return 0
    m = 0
    for child in parent.iterdir():
        if not child.is_dir():
            continue
        mo = _SLUG_RE.match(child.name)
        if mo:
            m = max(m, int(mo.group(1)))
    return m


def _allocate_upload_slug() -> str:
    """分配下一次上传的 `<idx>_<YYYYMMDD_HHMMSS>` slug.

    idx = max(pdf/uploads/*, out/uploads/*) + 1，双端取 max 防撞号。
    时间戳到秒；同秒并发上传时调用方负责串行（一般单张上传不会撞）。
    """
    nxt = max(
        _max_idx_in(DEFAULT_UPLOAD_PDF_ROOT),
        _max_idx_in(DEFAULT_UPLOAD_OUT_ROOT),
    ) + 1
    return f"{nxt}_{datetime.now():%Y%m%d_%H%M%S}"


def _resolve_png(pdf_path: Path, png_dir: Path) -> Path:
    """返回该 PDF 对应的 PNG 路径；不存在则即时渲染到 png_dir。"""
    png = png_dir / f"{pdf_path.stem}.png"
    if not png.exists():
        print(f"[render] PNG 不存在，渲染 {png.name} (zoom={RENDER_ZOOM})")
        _render_png(pdf_path, png)
    return png


# ----------------------- 对外函数：单 PDF 上传→出 JSON -----------------------
def extract_pdf(
    pdf_path: Union[str, Path],
    out_dir: Union[str, Path, None] = None,
    png_dir: Union[str, Path, None] = None,
    force: bool = False,
) -> Path:
    """上传 PDF 跑完整 pipeline，返回写好的 JSON 绝对路径。

    每次上传自动分配一个 `<idx>_<YYYYMMDD_HHMMSS>` slug：
      * 上传的 PDF 拷进  pdf/uploads/<slug>/<原文件名>.pdf
      * pipeline 输出落在 out/uploads/<slug>/，目录内结构和 batch run 一致
        即：<pdf_stem>.json + artifacts/<stem>/ + probe_cache/<stem>/ + trace/

    参数
    ----
    pdf_path : 待处理 PDF 的绝对/相对路径（必填）
    out_dir  : 覆盖默认 out/uploads/<slug>/；显式传则跳过 slug 分配
    png_dir  : PNG 缓存目录，默认 core/pdf/png/
               缺 PNG 时会自动用 fitz Matrix(3,3) 渲染并缓存
    force    : True 则即使该 slug 下 JSON 已存在也强制重跑

    返回
    ----
    Path : 输出 JSON 的绝对路径
    """
    pdf_src = Path(pdf_path).expanduser().resolve()
    if not pdf_src.exists():
        raise FileNotFoundError(f"PDF 不存在: {pdf_src}")
    if pdf_src.suffix.lower() != ".pdf":
        raise ValueError(f"不是 PDF 文件: {pdf_src}")

    # 显式 out_dir 走旧行为（不分配 slug，不拷 PDF）；默认走 slug 模式
    if out_dir is not None:
        out = Path(out_dir).expanduser().resolve()
        out.mkdir(parents=True, exist_ok=True)
        pdf = pdf_src
    else:
        slug = _allocate_upload_slug()
        upload_pdf_dir = DEFAULT_UPLOAD_PDF_ROOT / slug
        upload_pdf_dir.mkdir(parents=True, exist_ok=True)
        pdf = upload_pdf_dir / pdf_src.name
        if not pdf.exists():
            shutil.copy2(pdf_src, pdf)
        out = DEFAULT_UPLOAD_OUT_ROOT / slug
        out.mkdir(parents=True, exist_ok=True)
        print(f"[upload] slug={slug}")
        print(f"[upload] pdf  → {pdf}")
        print(f"[upload] out  → {out}")

    png_root = (
        Path(png_dir).expanduser().resolve() if png_dir else DEFAULT_PNG_DIR
    )
    png = _resolve_png(pdf, png_root)

    out_json = out / f"{pdf.stem}.json"
    if out_json.exists() and not force:
        print(f"[skip] {out_json} 已存在（传 force=True 可覆盖）")
        return out_json

    t0 = time.time()
    client = _client()
    from core.pipeline.exceptions import L0EmptyError
    from core.pipeline.types import PipelineResult
    try:
        result = run_pipeline(pdf, png, out, client)
    except L0EmptyError as e:
        result = PipelineResult(pdf_stem=pdf.stem, interfaces=[],
                                error=f"l0_empty: {e}", l0_mode="probe")
    elapsed = time.time() - t0
    n = len(result.interfaces)
    err = f" err={result.error}" if result.error else ""
    mode_tag = "" if result.l0_mode == "probe" else f"  [FALLBACK={result.l0_mode}]"
    print(f"[done] {pdf.name}  pins={n}  {elapsed:.1f}s{err}{mode_tag}")
    print(f"[json] {out_json}")
    return out_json


# ----------------------- polarion index 手动刷新 -----------------------
def refresh_polarion_index() -> int:
    """强制重新从 polarion 拉 CPM_DeviceIndexAssignment 并覆写本地 cache.

    默认 mapping 走 24h TTL 懒加载（首次 lookup 时若 md 过期才联网）。
    polarion 中途改了表想立即生效时调本函数 / 命令行 refresh-index。

    依赖环境变量 POLARION_USERNAME / POLARION_TOKEN。
    返回解析后的条目数（>=0）。
    """
    from core.mapping import query as _mq
    for var in ("POLARION_USERNAME", "POLARION_TOKEN"):
        if not os.environ.get(var):
            raise RuntimeError(f"环境变量 {var} 未设置，无法刷新 polarion index")
    t0 = time.time()
    table = _mq.refresh_cache()
    n = len(table)
    print(f"[polarion] 刷新完成  rows={n}  {time.time()-t0:.1f}s")
    print(f"[polarion] cache 目录 {_mq._CACHE_DIR}")
    return n


# ----------------------- 批量入口 -----------------------
def _process_one_batch(
    pdf: Path, png_dir: Path, out_dir: Path, errlog: Path, force: bool
) -> str:
    out_json = out_dir / f"{pdf.stem}.json"
    if out_json.exists() and not force:
        return f"SKIP  {pdf.name}"
    try:
        png = _resolve_png(pdf, png_dir)
    except Exception as e:
        with errlog.open("a") as f:
            f.write(f"{pdf.stem}\trender_failed\t{e!r}\n")
        return f"NOPNG {pdf.name}: {e!r}"
    t0 = time.time()
    try:
        result = run_pipeline(pdf, png, out_dir, _client())
        n = len(result.interfaces)
        mode_tag = ("" if result.l0_mode == "probe"
                    else f"  [FALLBACK={result.l0_mode}]")
        return (f"OK    {pdf.name}  pins={n}  "
                f"{time.time()-t0:.1f}s  err={result.error}{mode_tag}")
    except Exception as e:
        with errlog.open("a") as f:
            f.write(f"{pdf.stem}\tcrash\t{e!r}\n")
            f.write(traceback.format_exc())
        return f"CRASH {pdf.name}: {e!r}"


def run_batch(
    pdf_dir: Union[str, Path, None] = None,
    out_dir: Union[str, Path, None] = None,
    png_dir: Union[str, Path, None] = None,
    concurrency: int = 3,
    force: bool = False,
) -> Path:
    """批量跑一个目录下所有 PDF，返回输出目录路径。"""
    pdfs_root = Path(pdf_dir).resolve() if pdf_dir else DEFAULT_PDF_DIR
    out = Path(out_dir).resolve() if out_dir else (
        DEFAULT_OUT_ROOT / f"run_{datetime.now():%Y%m%d_%H%M%S}"
    )
    pngs = Path(png_dir).resolve() if png_dir else DEFAULT_PNG_DIR
    out.mkdir(parents=True, exist_ok=True)
    errlog = out / "errors.log"
    pdfs = sorted(pdfs_root.glob("*.pdf"))
    print(f"[batch] {len(pdfs)} 个 PDF，concurrency={concurrency}，out={out}")

    with ThreadPoolExecutor(max_workers=concurrency) as ex:
        futs = {
            ex.submit(_process_one_batch, p, pngs, out, errlog, force): p
            for p in pdfs
        }
        for fut in as_completed(futs):
            print(fut.result(), flush=True)
    print(f"[batch] 全部完成 → {out}")
    return out


# ----------------------- CLI -----------------------
def _build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="core.run",
        description="DCU 接线提取 pipeline 运行入口（单张 / 批量）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    sub = ap.add_subparsers(dest="cmd", required=True)

    ps = sub.add_parser("single", help="跑单张 PDF")
    ps.add_argument("pdf", help="PDF 路径")
    ps.add_argument(
        "--out", default=None,
        help=f"覆盖默认输出目录；默认自动建 {DEFAULT_UPLOAD_OUT_ROOT}/<idx>_<时间戳>/",
    )
    ps.add_argument("--png-dir", default=None,
                    help=f"PNG 缓存目录（默认 {DEFAULT_PNG_DIR}）")
    ps.add_argument("--force", action="store_true",
                    help="JSON 已存在也强制重跑")

    pa = sub.add_parser("all", help="跑一个目录下所有 PDF")
    pa.add_argument("--pdf-dir", default=None,
                    help=f"PDF 目录（默认 {DEFAULT_PDF_DIR}）")
    pa.add_argument("--png-dir", default=None,
                    help=f"PNG 缓存目录（默认 {DEFAULT_PNG_DIR}）")
    pa.add_argument("--out", default=None,
                    help="输出目录（默认 out/run_<时间戳>）")
    pa.add_argument("--concurrency", type=int, default=3)
    pa.add_argument("--force", action="store_true")

    sub.add_parser(
        "refresh-index",
        help="强制从 polarion 重新拉 CPM_DeviceIndexAssignment 并落盘 "
             "(等价 python -m core.mapping refresh)",
    )
    return ap


def main(argv: Optional[list] = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.cmd == "single":
        extract_pdf(args.pdf, out_dir=args.out,
                    png_dir=args.png_dir, force=args.force)
    elif args.cmd == "all":
        run_batch(pdf_dir=args.pdf_dir, out_dir=args.out,
                  png_dir=args.png_dir,
                  concurrency=args.concurrency, force=args.force)
    elif args.cmd == "refresh-index":
        refresh_polarion_index()
    return 0


if __name__ == "__main__":
    sys.exit(main())
