"""Export all 1-D wires from an MD90 vsdx to a CSV.

For every wire shape (anything with BeginX+EndX cells), we emit:
  page, wire_id, master, beginx, beginy, endx, endy,
  begin_glued_port, end_glued_port,
  begin_port_label, end_port_label,
  begin_device_hint, end_device_hint

`*_glued_port` is the shape ID of the port the wire's begin/end is glued to
(empty if free). `*_port_label` is best-effort "Xnnn.pin" recovered from
nearby labeled rectangles. `*_device_hint` is a nearby stencil name (e.g.
`heater.6613`) or substantive text label.

Usage:
    python3 export_wires.py <vsdx_path> <out_csv>
"""
import csv
import math
import re
import sys
import zipfile
import shutil
import tempfile
import os
import xml.etree.ElementTree as ET
from collections import defaultdict

NS = '{http://schemas.microsoft.com/office/visio/2012/main}'
CONNECTOR_RE = re.compile(r'^X\d{2,4}[A-Z]?$')


def parse_page(path):
    tree = ET.parse(path)
    root = tree.getroot()
    shapes = {}

    def walk(elem, parent=None, ox=0.0, oy=0.0):
        for sh in elem.findall(f'{NS}Shape'):
            sid = sh.get('ID')
            info = {
                'id': sid, 'name': sh.get('NameU') or sh.get('Name') or '',
                'master': sh.get('Master'),
                'text': '', 'pinx': 0.0, 'piny': 0.0, 'parent': parent,
                'width': 0.0, 'height': 0.0,
                'locpinx': 0.0, 'locpiny': 0.0,
                'beginx': None, 'beginy': None, 'endx': None, 'endy': None,
            }
            te = sh.find(f'{NS}Text')
            if te is not None:
                info['text'] = ''.join(te.itertext()).strip()
            for c in sh.findall(f'{NS}Cell'):
                n, v = c.get('N'), c.get('V')
                if v is None:
                    continue
                try:
                    fv = float(v)
                except ValueError:
                    continue
                if n == 'PinX': info['pinx'] = fv
                elif n == 'PinY': info['piny'] = fv
                elif n == 'Width': info['width'] = fv
                elif n == 'Height': info['height'] = fv
                elif n == 'LocPinX': info['locpinx'] = fv
                elif n == 'LocPinY': info['locpiny'] = fv
                elif n == 'BeginX': info['beginx'] = fv
                elif n == 'BeginY': info['beginy'] = fv
                elif n == 'EndX': info['endx'] = fv
                elif n == 'EndY': info['endy'] = fv
            info['absx'] = ox + info['pinx']
            info['absy'] = oy + info['piny']
            shapes[sid] = info
            subs = sh.find(f'{NS}Shapes')
            if subs is not None:
                walk(subs, sid, info['absx'] - info['locpinx'], info['absy'] - info['locpiny'])

    sr = root.find(f'{NS}Shapes')
    if sr is not None:
        walk(sr)

    # Connect entries: build per-wire begin/end map.
    # Each Connect says: connector_shape's BeginX/EndX is glued to port shape.
    glue_begin = {}  # wire_id -> port_id
    glue_end = {}
    cs = root.find(f'{NS}Connects')
    if cs is not None:
        for c in cs.findall(f'{NS}Connect'):
            wire = c.get('FromSheet')
            cell = c.get('FromCell')
            port = c.get('ToSheet')
            if cell == 'BeginX':
                glue_begin[wire] = port
            elif cell == 'EndX':
                glue_end[wire] = port

    return shapes, glue_begin, glue_end


def resolve_port_label(port_shape, shapes):
    """Return (connector_label, pin_label, device_hint) for a port shape."""
    px, py = port_shape['absx'], port_shape['absy']
    conn_candidates = []
    pin_candidates = []
    device_candidates = []
    for s in shapes.values():
        if s['id'] == port_shape['id']:
            continue
        dx = s['absx'] - px
        dy = s['absy'] - py
        if abs(dx) < 0.25 and abs(dy) < 1.5 and CONNECTOR_RE.match(s['text']):
            conn_candidates.append((abs(dy), s['text']))
        if abs(dx) < 0.30 and abs(dy) < 0.10 and s['text'] and len(s['text']) <= 6 \
                and not CONNECTOR_RE.match(s['text']):
            pin_candidates.append((math.hypot(dx, dy), s['text']))
        nm = s['name'].lower()
        d = math.hypot(dx, dy)
        if d < 3.0 and any(k in nm for k in
                ('heater', 'temp sens', 'fuse', 'inductor', 'pump',
                 'sens', 'relay', 'contactor', 'valve')):
            device_candidates.append((d, s['name']))
        if d < 2.0 and s['text'] and len(s['text']) > 2 \
                and not CONNECTOR_RE.match(s['text']) and not s['text'].isdigit():
            device_candidates.append((d, f'TEXT:{s["text"][:40]}'))
    conn_candidates.sort()
    pin_candidates.sort()
    device_candidates.sort()
    return (
        conn_candidates[0][1] if conn_candidates else '',
        pin_candidates[0][1] if pin_candidates else '',
        device_candidates[0][1] if device_candidates else '',
    )


def resolve_coord_label(x, y, shapes):
    """Resolve a free coordinate (no port) to a label by spatial proximity."""
    fake_port = {'id': '__fake__', 'absx': x, 'absy': y}
    return resolve_port_label(fake_port, shapes)


PAGE_NAMES = {
    'page1.xml': '4D',
    'page2.xml': 'CD',
    'page3.xml': 'CD_wo_IM',
}


def export(vsdx_path, out_csv):
    tmp = tempfile.mkdtemp(prefix='vsdx_')
    try:
        with zipfile.ZipFile(vsdx_path) as z:
            z.extractall(tmp)
        pages_dir = os.path.join(tmp, 'visio', 'pages')
        page_files = sorted(p for p in os.listdir(pages_dir)
                            if p.startswith('page') and p.endswith('.xml'))

        rows = []
        for pname in page_files:
            page_label = PAGE_NAMES.get(pname, pname)
            ppath = os.path.join(pages_dir, pname)
            shapes, gb, ge = parse_page(ppath)

            for sid, s in shapes.items():
                if s['beginx'] is None or s['endx'] is None:
                    continue
                begin_port = gb.get(sid, '')
                end_port = ge.get(sid, '')

                if begin_port and begin_port in shapes:
                    bc, bp, bd = resolve_port_label(shapes[begin_port], shapes)
                else:
                    bc, bp, bd = resolve_coord_label(s['beginx'], s['beginy'], shapes)

                if end_port and end_port in shapes:
                    ec, ep, ed = resolve_port_label(shapes[end_port], shapes)
                else:
                    ec, ep, ed = resolve_coord_label(s['endx'], s['endy'], shapes)

                rows.append({
                    'page': page_label,
                    'wire_id': sid,
                    'master': s['master'] or '',
                    'beginx': round(s['beginx'], 4),
                    'beginy': round(s['beginy'], 4),
                    'endx': round(s['endx'], 4),
                    'endy': round(s['endy'], 4),
                    'begin_glued_port': begin_port,
                    'end_glued_port': end_port,
                    'begin_connector': bc,
                    'begin_pin': bp,
                    'begin_device_hint': bd,
                    'end_connector': ec,
                    'end_pin': ep,
                    'end_device_hint': ed,
                })

        cols = ['page', 'wire_id', 'master',
                'beginx', 'beginy', 'endx', 'endy',
                'begin_glued_port', 'end_glued_port',
                'begin_connector', 'begin_pin', 'begin_device_hint',
                'end_connector', 'end_pin', 'end_device_hint']
        with open(out_csv, 'w', newline='') as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
        print(f'wrote {len(rows)} wire rows to {out_csv}')
        # quick summary
        per_page = defaultdict(int)
        glued = defaultdict(int)
        for r in rows:
            per_page[r['page']] += 1
            if r['begin_glued_port'] or r['end_glued_port']:
                glued[r['page']] += 1
        for p in per_page:
            print(f'  {p}: {per_page[p]} wires ({glued[p]} have >=1 glued end)')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        print('usage: export_wires.py <vsdx_path> <out_csv>', file=sys.stderr)
        sys.exit(1)
    export(sys.argv[1], sys.argv[2])
