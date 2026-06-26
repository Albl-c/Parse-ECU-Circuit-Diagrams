"""Run the full pipeline over a directory of PDFs, with per-PDF concurrency."""
from __future__ import annotations

import argparse
import os
import sys
import time
import traceback
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

from anthropic import Anthropic

from core.pipeline.controller import run_pipeline


def _client() -> Anthropic:
    return Anthropic(
        api_key=os.environ["ANTHROPIC_AUTH_TOKEN"],
        base_url=os.environ["ANTHROPIC_BASE_URL"],
    )


def _process_one(pdf: Path, png_dir: Path, out_dir: Path,
                 errlog_path: Path, force: bool) -> str:
    out_json = out_dir / f"{pdf.stem}.json"
    if out_json.exists() and not force:
        return f"SKIP {pdf.name}"
    png = png_dir / f"{pdf.stem}.png"
    if not png.exists():
        with errlog_path.open("a") as f:
            f.write(f"{pdf.stem}\tno_png\n")
        return f"NOPNG {pdf.name}"
    t0 = time.time()
    try:
        client = _client()
        result = run_pipeline(pdf, png, out_dir, client)
        elapsed = time.time() - t0
        n = len(result.interfaces)
        return f"OK   {pdf.name}  pins={n}  {elapsed:.1f}s  err={result.error}"
    except Exception as e:
        with errlog_path.open("a") as f:
            f.write(f"{pdf.stem}\tcrash\t{e!r}\n")
            f.write(traceback.format_exc())
        return f"CRASH {pdf.name}: {e!r}"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf-dir", required=True)
    ap.add_argument("--png-dir", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--concurrency", type=int, default=3)
    ap.add_argument("--force", action="store_true",
                    help="re-process PDFs whose JSON already exists")
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    errlog = out_dir / "errors.log"
    pdfs = sorted(Path(args.pdf_dir).glob("*.pdf"))
    print(f"[info] {len(pdfs)} PDFs, concurrency={args.concurrency}, out={out_dir}")

    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {ex.submit(_process_one, p, Path(args.png_dir), out_dir,
                          errlog, args.force): p for p in pdfs}
        for fut in as_completed(futs):
            print(fut.result(), flush=True)


if __name__ == "__main__":
    main()
