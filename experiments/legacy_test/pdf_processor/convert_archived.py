"""
将 test/pdf_processor/archived/ 下的所有 PDF 转换为图像，
输出到同一目录 test/pdf_processor/archived/，
图像主名与 PDF 主名一致（<stem>.png），PDF 与 PNG 共存。
仅取第一页（项目内 PDF 均为单页）。已存在的 PNG 会被覆盖。
"""
import sys
from pathlib import Path

import fitz

sys.path.append(str(Path(__file__).parent.parent))

from config import settings


def convert_one(pdf_path: Path, out_dir: Path, dpi: int) -> Path:
    doc = fitz.open(pdf_path)
    try:
        if len(doc) > 1:
            print(f"  ⚠️  {pdf_path.name} 有 {len(doc)} 页，只转第 1 页")
        page = doc[0]
        zoom = dpi / 72
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
        out_path = out_dir / f"{pdf_path.stem}.png"
        pix.save(out_path)
        return out_path
    finally:
        doc.close()


def main() -> int:
    src_dir = settings.PDF_PROCESSOR_DIR / "archived"
    out_dir = settings.PDF_PROCESSOR_DIR / "archived"
    dpi = settings.PDF_DPI

    if not src_dir.exists():
        print(f"❌ 源目录不存在: {src_dir}")
        return 1

    pdfs = sorted(src_dir.glob("*.pdf"))
    if not pdfs:
        print(f"⚠️  未找到 PDF: {src_dir}")
        return 0

    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"找到 {len(pdfs)} 个 PDF, DPI={dpi}, 输出目录: {out_dir}")

    successful, failed = 0, 0
    for idx, pdf in enumerate(pdfs, 1):
        try:
            out_path = convert_one(pdf, out_dir, dpi)
            size_mb = out_path.stat().st_size / (1024 * 1024)
            print(f"  [{idx}/{len(pdfs)}] ✓ {out_path.name} ({size_mb:.2f}MB)")
            successful += 1
        except Exception as e:
            print(f"  [{idx}/{len(pdfs)}] ❌ {pdf.name}: {e}")
            failed += 1

    print("\n" + "=" * 60)
    print(f"完成: 成功 {successful}/{len(pdfs)}, 失败 {failed}")
    print(f"输出目录: {out_dir}")
    return 0 if failed == 0 else 2


if __name__ == "__main__":
    sys.exit(main())
