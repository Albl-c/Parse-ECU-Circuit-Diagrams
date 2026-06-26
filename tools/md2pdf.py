"""Markdown → PDF, 中文友好。

用法：python tools/md2pdf.py <input.md> [output.pdf]
缺省输出与输入同目录、同名 .pdf。
"""
from __future__ import annotations

import sys
from pathlib import Path

import markdown
from weasyprint import CSS, HTML


CSS_TEXT = """
@page {
    size: A4;
    margin: 18mm 15mm 18mm 15mm;
    @bottom-center {
        content: counter(page) " / " counter(pages);
        font-size: 9pt;
        color: #888;
    }
}
body {
    font-family: "Noto Sans CJK SC", "Droid Sans Fallback",
                 "Source Han Sans CN", sans-serif;
    font-size: 10.5pt;
    line-height: 1.55;
    color: #222;
}
h1 { font-size: 20pt; border-bottom: 2px solid #333;
     padding-bottom: 4pt; margin-top: 0; page-break-before: always; }
h1:first-of-type { page-break-before: avoid; }
h2 { font-size: 15pt; border-bottom: 1px solid #ccc;
     padding-bottom: 3pt; margin-top: 18pt; }
h3 { font-size: 12.5pt; margin-top: 14pt; }
h4 { font-size: 11pt; margin-top: 12pt; }
p, li { font-size: 10.5pt; }
code {
    font-family: "DejaVu Sans Mono", "Noto Sans Mono CJK SC", monospace;
    background: #f4f4f4;
    padding: 1px 4px;
    border-radius: 3px;
    font-size: 9.5pt;
}
pre {
    background: #f6f8fa;
    border: 1px solid #ddd;
    border-radius: 4px;
    padding: 10pt;
    font-size: 9pt;
    line-height: 1.4;
    overflow-wrap: anywhere;
    page-break-inside: avoid;
}
pre code { background: none; padding: 0; }
table {
    border-collapse: collapse;
    width: 100%;
    margin: 8pt 0;
    page-break-inside: avoid;
}
th, td {
    border: 1px solid #bbb;
    padding: 4pt 6pt;
    font-size: 9.5pt;
    text-align: left;
    vertical-align: top;
}
th { background: #eee; }
blockquote {
    border-left: 4px solid #ccc;
    padding: 4pt 10pt;
    margin: 8pt 0;
    color: #555;
    background: #fafafa;
}
a { color: #0366d6; text-decoration: none; }
hr { border: none; border-top: 1px solid #ddd; margin: 14pt 0; }
"""


def convert(md_path: Path, pdf_path: Path) -> None:
    md_text = md_path.read_text(encoding="utf-8")
    html_body = markdown.markdown(
        md_text,
        extensions=["tables", "fenced_code", "toc", "sane_lists"],
    )
    html_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{md_path.stem}</title></head>
<body>{html_body}</body>
</html>"""
    HTML(string=html_doc).write_pdf(
        str(pdf_path),
        stylesheets=[CSS(string=CSS_TEXT)],
    )
    print(f"[md2pdf] {md_path} -> {pdf_path}  ({pdf_path.stat().st_size} bytes)")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)
    src = Path(sys.argv[1]).resolve()
    dst = Path(sys.argv[2]).resolve() if len(sys.argv) >= 3 \
        else src.with_suffix(".pdf")
    convert(src, dst)
