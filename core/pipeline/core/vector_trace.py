"""PDF vector layer parsing + BFS pin tracing.

Two bug fixes vs the baseline (docs/core/batch_extract.py):

1. 'c' (cubic bezier) path segments now bridge the graph by their first +
   last anchors. The baseline only walks 'l' segments and silently drops
   ~32% of geometry in real DCU PDFs — wire "bridges" that arc over other
   wires look like two disconnected line stubs to a line-only BFS.

2. BFS that walks to a non-pin leaf (a path tail that disappears into a
   device symbol's edge instead of hitting another yellow pin) now returns
   Endpoint(kind="dead_end", xy=<that leaf>) instead of None. Downstream
   crop+Opus can still answer at the dead-end location.
"""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from typing import Any, Optional

from core.pipeline.types import Endpoint


YELLOW = (1.0, 0.800000011920929, 0.0)

# Max chord length for a 'c' bezier to count as a wire bridge. Longer arcs
# are device-body geometry (round corners on enclosures, LED bodies, etc.)
# and BFS must treat their endpoints as terminators, not edges.
BEZIER_BRIDGE_MAX_PT = 8.0

# Tolerance for "perfectly horizontal" / "perfectly vertical" line classification.
WIRE_AXIS_EPS = 0.5

# When snapping a pin's theoretical entry point to a real graph node, search
# outward (away from the pin polygon) up to this many points. Covers the
# 0.5pt snap grid + PDF drawing's 1-3pt visual gap between yellow pin
# polygon and the first wire vertex (observed up to 3.08pt on sheet4 X503/
# X208/X305). Also re-used by L0 filter_has_external_wire so the two stages
# agree on what counts as "wire touching pin". Inward depth stays tight so
# we don't grab a node from the pin's far edge.
WIRE_SEARCH_OUT_PT = 3.5
WIRE_SEARCH_IN_PT = 0.5


def _is_wire_item(it, eps: float = WIRE_AXIS_EPS) -> bool:
    """True iff drawing item is a wire-shaped geometry.

    Whitelist:
      - 'l' lines that are axis-aligned (horizontal or vertical) within eps
      - 'c' beziers whose chord (p1 -> p4) is shorter than BEZIER_BRIDGE_MAX_PT
        (these are the short over-arcs DCU schematics use to bridge crossing
        wires)
    Everything else (diagonal lines, rectangles, quads, long arcs) is device
    body and must terminate BFS.
    """
    try:
        kind = it[0]
        if kind == "l":
            p1, p2 = it[1], it[2]
            return abs(p1.y - p2.y) < eps or abs(p1.x - p2.x) < eps
        if kind == "c" and len(it) >= 5:
            p1, p2 = it[1], it[-1]
            dx, dy = p2.x - p1.x, p2.y - p1.y
            return (dx * dx + dy * dy) ** 0.5 < BEZIER_BRIDGE_MAX_PT
    except (AttributeError, IndexError, TypeError):
        return False
    return False


def _snap(pt) -> tuple[float, float]:
    """Round to 0.5 pt grid so float jitter doesn't fragment the graph."""
    if isinstance(pt, tuple):
        return (round(pt[0] * 2) / 2, round(pt[1] * 2) / 2)
    return (round(pt.x * 2) / 2, round(pt.y * 2) / 2)


def _pin_theoretical_entries(
    drawing,
) -> Optional[tuple[str, list[tuple[float, float]]]]:
    """Geometric guess: pin polygon → (orientation, [entry points]).

    Uses 'l' edge frequency (short-edge flat coord) or bbox-edge midpoints.
    Returned points are *theoretical* — they often miss the real graph node
    by ~0.1-0.5pt of PDF float jitter and snap-grid boundary effects.
    """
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
    mx, my = (bb.x0 + bb.x1) / 2, (bb.y0 + bb.y1) / 2
    return orient, [(bb.x0, my), (bb.x1, my), (mx, bb.y0), (mx, bb.y1)]


def _snap_to_graph_node(
    bb, orient: str, theo_pt: tuple[float, float], graph_keys,
) -> tuple[float, float]:
    """Theoretical entry → nearest real graph node (or theo_pt if none in band).

    Searches a thin band that extends WIRE_SEARCH_OUT_PT outside the pin
    polygon along the normal, WIRE_SEARCH_IN_PT inside, and is clamped to
    the pin's short-edge extent so we cannot pick up a neighbouring pin's
    node. Used so BFS starts on a node that actually exists in ``graph``.
    """
    fx, fy = theo_pt
    if orient == "H":
        # Pin extends along x; short edge is vertical (along y).
        # Normal = ±x outward from pin bbox toward the wire.
        pin_mid_x = (bb.x0 + bb.x1) / 2
        if fx >= pin_mid_x:
            x_lo, x_hi = fx - WIRE_SEARCH_IN_PT, fx + WIRE_SEARCH_OUT_PT
        else:
            x_lo, x_hi = fx - WIRE_SEARCH_OUT_PT, fx + WIRE_SEARCH_IN_PT
        y_lo, y_hi = bb.y0, bb.y1
    else:
        pin_mid_y = (bb.y0 + bb.y1) / 2
        if fy >= pin_mid_y:
            y_lo, y_hi = fy - WIRE_SEARCH_IN_PT, fy + WIRE_SEARCH_OUT_PT
        else:
            y_lo, y_hi = fy - WIRE_SEARCH_OUT_PT, fy + WIRE_SEARCH_IN_PT
        x_lo, x_hi = bb.x0, bb.x1

    best: Optional[tuple[float, tuple[float, float]]] = None
    for (gx, gy) in graph_keys:
        if x_lo <= gx <= x_hi and y_lo <= gy <= y_hi:
            d2 = (gx - fx) ** 2 + (gy - fy) ** 2
            if best is None or d2 < best[0]:
                best = (d2, (gx, gy))
    return best[1] if best else theo_pt


def _build_graph_from_drawings(
    drawings, skip_ids: set[int]
) -> tuple[dict, dict[tuple[float, float], tuple[float, float]]]:
    """Build wire adjacency graph + non-wire endpoint map.

    Wire items (axis-aligned 'l', short-chord 'c' bridges) contribute edges
    to ``graph``. All other 'l' / 'c' items (diagonals, long arcs that form
    device bodies like resistor zigzags, inductor coils, buzzer ovals) have
    their snapped endpoints recorded in ``non_wire_nodes`` instead, mapping
    snapped key -> original raw PDF xy. BFS treats these as terminators.

    'qu' Quad / 're' Rect items are still skipped — they carry no useful
    topology (fills, frames).
    """
    graph: dict[tuple[float, float], set] = defaultdict(set)
    non_wire_nodes: dict[tuple[float, float], tuple[float, float]] = {}
    for idx, d in enumerate(drawings):
        if idx in skip_ids:
            continue
        for it in d.get("items", ()):
            kind = it[0]
            if kind == "l":
                p1_raw, p2_raw = it[1], it[2]
            elif kind == "c" and len(it) >= 5:
                p1_raw, p2_raw = it[1], it[-1]
            else:
                continue
            try:
                a, b = _snap(p1_raw), _snap(p2_raw)
                raw_a = (float(p1_raw.x), float(p1_raw.y))
                raw_b = (float(p2_raw.x), float(p2_raw.y))
            except (AttributeError, TypeError):
                continue
            if a == b:
                continue
            if _is_wire_item(it):
                graph[a].add(b)
                graph[b].add(a)
            else:
                non_wire_nodes.setdefault(a, raw_a)
                non_wire_nodes.setdefault(b, raw_b)
    return graph, non_wire_nodes


def build_pins_and_graph(page) -> tuple[list[dict], dict, dict, dict]:
    """Wrap fitz Page → (pins, graph, pin_wire_nodes, non_wire_nodes).

    Two-pass: identify yellow pin polygons + their theoretical entries first,
    build the wire graph excluding pin geometry, then snap each entry to the
    nearest real graph node. BFS otherwise stalls when a snap-grid boundary
    sits between the geometric centre and the actual wire endpoint.
    """
    drs = page.get_drawings()
    pin_ids: set[int] = set()
    pre_pins: list[dict] = []
    for idx, d in enumerate(drs):
        if d.get("fill") != YELLOW:
            continue
        res = _pin_theoretical_entries(d)
        if not res:
            continue
        orient, theo_entries = res
        pre_pins.append({
            "rect": d["rect"], "theo_entries": theo_entries,
            "id": idx, "orient": orient,
        })
        pin_ids.add(idx)

    graph, non_wire_nodes = _build_graph_from_drawings(drs, skip_ids=pin_ids)
    graph_keys = list(graph.keys())

    pins: list[dict] = []
    for pp in pre_pins:
        entries = [
            _snap_to_graph_node(pp["rect"], pp["orient"], te, graph_keys)
            for te in pp["theo_entries"]
        ]
        pins.append({
            "rect": pp["rect"], "wire_entries": entries,
            "id": pp["id"], "orient": pp["orient"],
        })

    seen, uniq = set(), []
    for p in pins:
        k = (round(p["rect"].x0, 1), round(p["rect"].y0, 1),
             round(p["rect"].x1, 1), round(p["rect"].y1, 1))
        if k in seen:
            continue
        seen.add(k)
        uniq.append(p)
    pins = uniq

    pin_wire_nodes: dict[tuple[float, float], dict] = {}
    for pn in pins:
        for we in pn["wire_entries"]:
            pin_wire_nodes[_snap(we)] = pn
    # Pin entries always win over any incidental non-wire endpoint at the
    # same snapped node.
    for k in pin_wire_nodes:
        non_wire_nodes.pop(k, None)
    return pins, graph, pin_wire_nodes, non_wire_nodes


def _path_length_pt(path: list[tuple[float, float]]) -> float:
    total = 0.0
    for i in range(1, len(path)):
        dx = path[i][0] - path[i - 1][0]
        dy = path[i][1] - path[i - 1][1]
        total += (dx * dx + dy * dy) ** 0.5
    return total


def trace_pin(
    pn: dict,
    graph: dict,
    pin_wire_nodes: dict,
    non_wire_nodes: Optional[dict] = None,
) -> Endpoint:
    """BFS from a pin's wire entry. Four outcomes:

    - reaches another yellow pin           -> Endpoint(kind='pin', pin_id, xy)
    - reaches a non-wire device-body node  -> Endpoint(kind='non_wire', xy=raw PDF xy)
    - exhausts queue without hitting either-> Endpoint(kind='dead_end', xy=deepest non-pin node)
    - no edges at all from any entry       -> Endpoint(kind='none', xy=None)
    """
    if non_wire_nodes is None:
        non_wire_nodes = {}
    starts = [_snap(we) for we in pn["wire_entries"]]
    visited = set(starts)
    q = deque([(s, [s]) for s in starts if s in graph])
    if not q:
        return Endpoint(kind="none", pin_id=None, xy=None, path_length_pt=0.0)

    deepest_path: list[tuple[float, float]] = []
    while q:
        node, path = q.popleft()
        if len(path) > len(deepest_path):
            deepest_path = path
        for nb in graph.get(node, ()):
            if nb in visited:
                continue
            visited.add(nb)
            new_path = path + [nb]
            if nb in pin_wire_nodes and pin_wire_nodes[nb] is not pn:
                target = pin_wire_nodes[nb]
                return Endpoint(kind="pin", pin_id=target["id"], xy=nb,
                                path_length_pt=_path_length_pt(new_path))
            if nb in non_wire_nodes:
                return Endpoint(kind="non_wire", pin_id=None,
                                xy=non_wire_nodes[nb],
                                path_length_pt=_path_length_pt(new_path))
            q.append((nb, new_path))

    if deepest_path and deepest_path[-1] not in pin_wire_nodes:
        return Endpoint(kind="dead_end", pin_id=None, xy=deepest_path[-1],
                        path_length_pt=_path_length_pt(deepest_path))
    return Endpoint(kind="none", pin_id=None, xy=None, path_length_pt=0.0)
