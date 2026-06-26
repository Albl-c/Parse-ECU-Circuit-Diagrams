"""
Batch DCU interface wiring extractor.

Per PDF: locate each specified X-code interface, trace each pin via the PDF
vector layer, crop the same-named PNG around the wire endpoint with a red
anchor, and ask Claude Opus 4.7 (via litellm proxy) for the device + terminal.

Empty pins (BFS finds no endpoint) are recorded directly without calling Opus.

Output per run:
  <out>/<pdf_stem>.json          # one PDF, all interfaces, all pins
  <out>/crops/<pdf_stem>/*.png   # red-anchor crops sent to Opus
  <out>/summary.csv              # one row per pin (appended as PDFs finish)
  <out>/errors.log               # interface_not_found / png_missing / opus_failed

Usage:
  python batch_extract.py \
    --pdf-dir test/pdfs/archived \
    --png-dir test/pdf_processor/archived \
    --interfaces X304,X305,X309,X310 \
    --out out/batch_run/

Requires env: ANTHROPIC_AUTH_TOKEN, ANTHROPIC_BASE_URL (litellm proxy).
"""

import argparse
import base64
import csv
import json
import os
import re
import time
from collections import Counter, defaultdict, deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fitz
from anthropic import Anthropic
from PIL import Image, ImageDraw

YELLOW = (1.0, 0.800000011920929, 0.0)
SYSTEM_PROMPT = (
    "You are reading a wiring schematic crop. A red circle + crosshair marks "
    "one terminal pin on a device. Identify the device and the specific "
    "terminal the marker is on. Return STRICT JSON only with keys: device, "
    "terminal, confidence (high|medium|low), notes. "
    "device = labeled device name above/beside the symbol (verbatim, include "
    "spec in parentheses if present). "
    "terminal = label printed on/next to the marked pin (e.g. '+', '-', "
    "'LED+'); positional descriptor if no label. "
    "Lower confidence if marker lands between pins."
)


# ------------------ vector parsing ------------------

def _snap(pt):
    if isinstance(pt, tuple):
        return (round(pt[0] * 2) / 2, round(pt[1] * 2) / 2)
    return (round(pt.x * 2) / 2, round(pt.y * 2) / 2)


def _pin_wire_entries(drawing):
    bb = drawing["rect"]
    w, h = bb.x1 - bb.x0, bb.y1 - bb.y0
    if w < 2 or h < 2 or max(w, h) / min(w, h) < 1.7:
        return None
    orient = "H" if w > h else "V"
    l_items = [it for it in drawing["items"] if it[0] == "l"]
    if l_items:
        xc, yc = Counter(), Counter()
        for it in l_items:
            xc[round(it[1].x, 1)] += 1
            xc[round(it[2].x, 1)] += 1
            yc[round(it[1].y, 1)] += 1
            yc[round(it[2].y, 1)] += 1
        if orient == "H":
            flat_x = max(xc.items(), key=lambda kv: kv[1])[0]
            return orient, [(flat_x, (bb.y0 + bb.y1) / 2)]
        flat_y = max(yc.items(), key=lambda kv: kv[1])[0]
        return orient, [((bb.x0 + bb.x1) / 2, flat_y)]
    # rectangle pin: all 4 side midpoints
    mx, my = (bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2
    return orient, [
        (bb.x0, my), (bb.x1, my),
        (mx, bb.y0), (mx, bb.y1),
    ]


def build_pins_and_graph(page):
    drs = page.get_drawings()
    pin_ids, pins = set(), []
    for idx, d in enumerate(drs):
        if d.get("fill") != YELLOW:
            continue
        res = _pin_wire_entries(d)
        if not res:
            continue
        orient, entries = res
        pins.append({
            "rect": d["rect"], "wire_entries": entries,
            "id": idx, "orient": orient,
        })
        pin_ids.add(idx)
    seen, uniq = set(), []
    for p in pins:
        k = (round(p["rect"].x0, 1), round(p["rect"].y0, 1),
             round(p["rect"].x1, 1), round(p["rect"].y1, 1))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(p)
    pins = uniq
    graph = defaultdict(set)
    for idx, d in enumerate(drs):
        if idx in pin_ids:
            continue
        for it in d["items"]:
            if it[0] == "l":
                a, b = _snap(it[1]), _snap(it[2])
                if a == b:
                    continue
                graph[a].add(b)
                graph[b].add(a)
    pin_wire_nodes = {}
    for pn in pins:
        for we in pn["wire_entries"]:
            pin_wire_nodes[_snap(we)] = pn
    return pins, graph, pin_wire_nodes


def trace_pin(pn, graph, pin_wire_nodes):
    starts = [_snap(we) for we in pn["wire_entries"]]
    visited = set(starts)
    q = deque([(s, [s]) for s in starts if s in graph])
    while q:
        node, path = q.popleft()
        for nb in graph.get(node, ()):
            if nb in visited:
                continue
            visited.add(nb)
            new_path = path + [nb]
            if nb in pin_wire_nodes and pin_wire_nodes[nb] is not pn:
                return pin_wire_nodes[nb], new_path
            q.append((nb, new_path))
    return None, None


# ------------------ interface + pin label discovery ------------------

X_CODE_RE = re.compile(r"^X\d{3}$")


def find_interface_pins(page, all_pins, x_code):
    words = page.get_text("words")
    matches = [w for w in words if w[4].strip() == x_code]
    if not matches:
        return None
    label = matches[0]
    label_x = (label[0] + label[2]) / 2
    label_y = (label[1] + label[3]) / 2

    x_labels = [
        ((w[0] + w[2]) / 2, (w[1] + w[3]) / 2, w[4].strip())
        for w in words if X_CODE_RE.match(w[4].strip())
    ]
    above = [wy for wx, wy, _ in x_labels
             if wy < label_y - 5 and abs(wx - label_x) < 40]
    next_y_above = max(above) if above else 0.0

    iface_pins = []
    for p in all_pins:
        py = (p["rect"].y0 + p["rect"].y1) / 2
        px = (p["rect"].x0 + p["rect"].x1) / 2
        if next_y_above < py < label_y and abs(px - label_x) < 40:
            iface_pins.append(p)
    iface_pins.sort(key=lambda p: (p["rect"].y0 + p["rect"].y1) / 2)
    return iface_pins


def get_pin_label(page, pin):
    words = page.get_text("words")
    py = (pin["rect"].y0 + pin["rect"].y1) / 2
    candidates = []
    for w in words:
        wx0, wy0, wx1, wy1, text = w[:5]
        wmid_y = (wy0 + wy1) / 2
        if abs(wmid_y - py) < 4 and wx0 > pin["rect"].x1 - 1 and wx0 - pin["rect"].x1 < 80:
            candidates.append((wx0, text.strip()))
    if not candidates:
        return None
    candidates.sort()
    out = [candidates[0][1]]
    prev_x = candidates[0][0]
    for x, t in candidates[1:]:
        if x - prev_x > 25:
            break
        out.append(t)
        prev_x = x
    return " ".join(out).strip()


# ------------------ crop + Opus ------------------

def crop_with_anchor(png_img, scale, endpoint_rect, pad=700, out_path=None):
    cx_pdf = (endpoint_rect.x0 + endpoint_rect.x1) / 2
    cy_pdf = (endpoint_rect.y0 + endpoint_rect.y1) / 2
    cx, cy = cx_pdf * scale, cy_pdf * scale
    x0 = max(0, int(cx - pad))
    y0 = max(0, int(cy - pad))
    x1 = min(png_img.size[0], int(cx + pad))
    y1 = min(png_img.size[1], int(cy + pad))
    crop = png_img.crop((x0, y0, x1, y1)).copy()
    draw = ImageDraw.Draw(crop)
    ax, ay = cx - x0, cy - y0
    r = 28
    draw.ellipse((ax - r, ay - r, ax + r, ay + r), outline="red", width=8)
    draw.line((ax - r * 2, ay, ax + r * 2, ay), fill="red", width=4)
    draw.line((ax, ay - r * 2, ax, ay + r * 2), fill="red", width=4)
    if out_path:
        crop.save(out_path)
    return crop


def ask_opus(client, crop_path, hint, retries=2):
    img_b64 = base64.b64encode(open(crop_path, "rb").read()).decode()
    last_err = None
    for _ in range(retries + 1):
        try:
            msg = client.messages.create(
                model="claude-opus-4-7",
                max_tokens=400,
                system=SYSTEM_PROMPT,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "image", "source": {"type": "base64",
                                                     "media_type": "image/png",
                                                     "data": img_b64}},
                        {"type": "text", "text": hint},
                    ],
                }],
            )
            txt = msg.content[0].text.strip()
            if txt.startswith("```"):
                txt = txt.strip("`")
                if "\n" in txt:
                    txt = txt.split("\n", 1)[1]
                if txt.endswith("```"):
                    txt = txt[:-3]
                if txt.startswith("json"):
                    txt = txt[4:]
            return json.loads(txt.strip())
        except Exception as e:
            last_err = str(e)
            time.sleep(1)
    return {"error": last_err}


# ------------------ per-PDF pipeline ------------------

def _safe_name(s):
    return (s.replace("+", "plus").replace("-", "minus")
             .replace("/", "_").replace(" ", "_").replace(",", "")
             .replace("(", "").replace(")", ""))


def process_pdf(pdf_path, png_dir, interfaces, out_dir, concurrency, client, errlog):
    stem = Path(pdf_path).stem
    png_path = Path(png_dir) / f"{stem}.png"
    pdf_out = Path(out_dir) / f"{stem}.json"
    crop_root = Path(out_dir) / "crops" / stem
    crop_root.mkdir(parents=True, exist_ok=True)

    doc = fitz.open(pdf_path)
    page = doc[0]
    pdf_w, pdf_h = page.rect.x1, page.rect.y1

    png_img, scale = None, None
    if png_path.exists():
        png_img = Image.open(png_path).convert("RGB")
        scale = png_img.size[0] / pdf_w
    else:
        # Render page from PDF directly (no external PNG required)
        zoom = 3.0
        pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom))
        png_img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        scale = zoom

    all_pins, graph, pin_wire_nodes = build_pins_and_graph(page)
    result = {"pdf": stem, "pdf_page_size": [pdf_w, pdf_h], "interfaces": {}}

    for x_code in interfaces:
        iface_pins = find_interface_pins(page, all_pins, x_code)
        if iface_pins is None:
            errlog.write(f"{stem}\t{x_code}\tinterface_not_found\n")
            result["interfaces"][x_code] = {"status": "not_found", "pins": []}
            continue
        if not iface_pins:
            errlog.write(f"{stem}\t{x_code}\tno_pins_under_label\n")
            result["interfaces"][x_code] = {"status": "no_pins", "pins": []}
            continue

        recs = []
        for i, pn in enumerate(iface_pins, 1):
            label = get_pin_label(page, pn) or f"pin{i}"
            target, _ = trace_pin(pn, graph, pin_wire_nodes)
            recs.append({"idx": i, "label": label, "pin": pn, "endpoint": target})

        def work(rec):
            out = {
                "pin_index": rec["idx"],
                "pin_label": rec["label"],
                "pin_rect_pdf": [rec["pin"]["rect"].x0, rec["pin"]["rect"].y0,
                                 rec["pin"]["rect"].x1, rec["pin"]["rect"].y1],
            }
            if rec["endpoint"] is None:
                out.update(status="empty", endpoint_device=None,
                           endpoint_terminal=None, confidence="n/a")
                return out
            ep_rect = rec["endpoint"]["rect"]
            out["endpoint_rect_pdf"] = [ep_rect.x0, ep_rect.y0, ep_rect.x1, ep_rect.y1]
            if png_img is None:
                out.update(status="connected_no_png")
                errlog.write(f"{stem}\t{x_code}\t{rec['label']}\tno_png\n")
                return out
            crop_path = crop_root / f"{x_code}_{rec['idx']:02d}_{_safe_name(rec['label'])}.png"
            crop_with_anchor(png_img, scale, ep_rect, out_path=str(crop_path))
            out["crop"] = str(crop_path)
            hint = (f"Interface {x_code} source-side pin label: "
                    f"'{rec['label']}'. Marker is on device-side endpoint.")
            res = ask_opus(client, str(crop_path), hint)
            if "error" in res:
                out.update(status="opus_failed", opus_error=res["error"])
                errlog.write(f"{stem}\t{x_code}\t{rec['label']}\topus_failed\t{res['error']}\n")
            else:
                out.update(
                    status="connected",
                    endpoint_device=res.get("device"),
                    endpoint_terminal=res.get("terminal"),
                    confidence=res.get("confidence"),
                    notes=res.get("notes"),
                )
            return out

        with ThreadPoolExecutor(max_workers=concurrency) as ex:
            pin_results = list(ex.map(work, recs))
        pin_results.sort(key=lambda r: r["pin_index"])
        result["interfaces"][x_code] = {"status": "ok", "pins": pin_results}

    pdf_out.parent.mkdir(parents=True, exist_ok=True)
    with open(pdf_out, "w") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    return result


def append_summary(summary_csv, result):
    rows = []
    for x_code, info in result["interfaces"].items():
        if info["status"] != "ok":
            rows.append([result["pdf"], x_code, "", "", "", "", info["status"]])
            continue
        for p in info["pins"]:
            rows.append([
                result["pdf"], x_code, p.get("pin_label", ""),
                p.get("endpoint_device", "") or "",
                p.get("endpoint_terminal", "") or "",
                p.get("confidence", "") or "",
                p["status"],
            ])
    new = not summary_csv.exists()
    with open(summary_csv, "a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["pdf", "interface", "pin", "endpoint_device",
                        "endpoint_terminal", "confidence", "status"])
        w.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pdf-dir", required=True)
    ap.add_argument("--png-dir", default="test/pdf_processor/archived")
    ap.add_argument("--interfaces", default="X304,X305,X309,X310")
    ap.add_argument("--out", required=True)
    ap.add_argument("--concurrency", type=int, default=5)
    ap.add_argument("--force", action="store_true",
                    help="re-process PDFs whose JSON already exists")
    args = ap.parse_args()

    interfaces = [i.strip() for i in args.interfaces.split(",")]
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    summary_csv = out_dir / "summary.csv"
    errlog_path = out_dir / "errors.log"

    client = Anthropic(
        api_key=os.environ["ANTHROPIC_AUTH_TOKEN"],
        base_url=os.environ["ANTHROPIC_BASE_URL"],
    )

    pdfs = sorted(Path(args.pdf_dir).glob("*.pdf"))
    print(f"Found {len(pdfs)} PDFs")

    with open(errlog_path, "a") as errlog:
        errlog.write(f"\n# run at {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        for i, pdf in enumerate(pdfs, 1):
            pdf_out = out_dir / f"{pdf.stem}.json"
            if pdf_out.exists() and not args.force:
                print(f"[{i}/{len(pdfs)}] {pdf.name}  SKIP (already done)")
                continue
            print(f"[{i}/{len(pdfs)}] {pdf.name}")
            t0 = time.time()
            try:
                result = process_pdf(str(pdf), args.png_dir, interfaces,
                                     str(out_dir), args.concurrency, client, errlog)
                append_summary(summary_csv, result)
                # short per-PDF summary line
                ok_count = sum(
                    1 for info in result["interfaces"].values()
                    if info["status"] == "ok" for p in info["pins"]
                    if p["status"] == "connected"
                )
                empty_count = sum(
                    1 for info in result["interfaces"].values()
                    if info["status"] == "ok" for p in info["pins"]
                    if p["status"] == "empty"
                )
                print(f"  done {time.time()-t0:.1f}s  connected={ok_count} empty={empty_count}")
            except Exception as e:
                errlog.write(f"{pdf.stem}\t-\tcrashed\t{e}\n")
                print(f"  CRASHED: {e}")
            errlog.flush()


if __name__ == "__main__":
    main()
