"""把 v2 prompt 跑出的 results_v2_*.json 渲染为按图分组的 markdown 表。

仅处理 v2 结果。v1 / 未知版本的 record 会被跳过(在 md 里留一行提示)。
表头固定 4 列(ECU Type | Interface | Device Type | Connector);
若该图有任意行带 `_violations`,整张表升为 5 列,末列 Violations。

排序在本模块渲染端完成(不要求模型/analyzer 排序):
  ecu_type 升序 → interface 字典序 → connector 字典序
"""
import json
import sys
from pathlib import Path
from typing import Any

BASE_HEADERS = ["ECU Type", "Interface", "Device Type", "Connector"]
VIOLATION_HEADER = "Violations"


def _cell(v: Any) -> str:
    if v is None:
        return ""
    return str(v).replace("|", "\\|").replace("\n", " ").replace("\r", " ").strip()


def _sort_key(item: dict) -> tuple:
    return (
        str(item.get("ecu_type") or ""),
        str(item.get("interface") or ""),
        str(item.get("connector") or ""),
    )


def _render_table(rows: list[dict]) -> str:
    has_violation = any(r.get("_violations") for r in rows)
    headers = BASE_HEADERS + ([VIOLATION_HEADER] if has_violation else [])

    def row_cells(r: dict) -> list[str]:
        base = [
            _cell(r.get("ecu_type")),
            _cell(r.get("interface")),
            _cell(r.get("device_type")),
            _cell(r.get("connector")),
        ]
        if has_violation:
            vs = r.get("_violations") or []
            base.append(_cell("; ".join(vs)) if vs else "")
        return base

    body = [row_cells(r) for r in rows]

    widths = [len(h) for h in headers]
    for row in body:
        for i, cell in enumerate(row):
            if len(cell) > widths[i]:
                widths[i] = len(cell)

    def line(cells: list[str]) -> str:
        return "| " + " | ".join(c.ljust(w) for c, w in zip(cells, widths)) + " |"

    sep = "|" + "|".join("-" * (w + 2) for w in widths) + "|"
    out = [line(headers), sep]
    for row in body:
        out.append(line(row))
    return "\n".join(out)


def _render_record(idx: int, rec: dict) -> str:
    img = rec.get("image", "")
    success = bool(rec.get("overall_success"))
    pv = rec.get("prompt_version")

    if pv != "v2":
        return f"> 跳过非 v2 记录: {img} (prompt_version={pv!r})\n"

    icon = "✅" if success else "❌"
    chunks = [f"## {idx}. {img} {icon}\n"]

    elapsed = rec.get("elapsed")
    pd = rec.get("parsed_data") or {}
    ifaces = list(pd.get("interfaces") or [])
    notes = pd.get("notes") or ""
    flagged = sum(1 for i in ifaces if i.get("_violations"))

    meta = f"- prompt: `{pv}`  \n"
    meta += (f"- elapsed: {elapsed:.1f}s  \n"
             if isinstance(elapsed, (int, float)) else "- elapsed: N/A  \n")
    meta += f"- interfaces: {len(ifaces)}"
    if flagged:
        meta += f"  (⚠ {flagged} 行带软警告)"
    meta += "\n"
    chunks.append(meta)

    if not success:
        err = rec.get("validation_error") or rec.get("api_error") or "(未知错误)"
        chunks.append(f"\n**失败**: {err}\n")
    elif ifaces:
        sorted_rows = sorted(ifaces, key=_sort_key)
        chunks.append("\n" + _render_table(sorted_rows) + "\n")
    else:
        chunks.append("\n_(无接口)_\n")

    if notes:
        chunks.append(f"\n> notes: {notes}\n")

    chunks.append("\n---\n")
    return "\n".join(chunks)


def render(records: list[dict]) -> str:
    v2_count = sum(1 for r in records if r.get("prompt_version") == "v2")
    head = [
        "# L2 v2 测试结果\n",
        f"共 {len(records)} 条记录,其中 v2 = {v2_count} 条。\n",
        "---\n",
    ]
    body = [_render_record(i + 1, rec) for i, rec in enumerate(records)]
    return "\n".join(head + body)


def convert_file(src: Path) -> Path:
    records = json.loads(src.read_text(encoding="utf-8"))
    if not isinstance(records, list):
        records = [records]
    out = src.with_suffix(".md")
    out.write_text(render(records), encoding="utf-8")
    return out


def main():
    if len(sys.argv) < 2:
        print("用法: python -m analysis.json_to_md <input.json> [<input2.json> ...]",
              file=sys.stderr)
        sys.exit(1)
    for arg in sys.argv[1:]:
        path = Path(arg)
        out = convert_file(path)
        print(f"wrote: {out}")


if __name__ == "__main__":
    main()
