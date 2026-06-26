"""Vector layer BFS — must handle bezier bridges and dead-ends."""
from types import SimpleNamespace
from unittest.mock import MagicMock

from core.pipeline.core.vector_trace import (
    _snap, _build_graph_from_drawings, trace_pin,
)


def _rect(x0, y0, x1, y1):
    return SimpleNamespace(x0=x0, y0=y0, x1=x1, y1=y1)


def _line(p1, p2):
    """Drawing item shaped like fitz returns for 'l'."""
    return ("l", SimpleNamespace(x=p1[0], y=p1[1]),
                 SimpleNamespace(x=p2[0], y=p2[1]))


def _curve(p1, c1, c2, p2):
    """Drawing item shaped like fitz returns for 'c': (kind, p1, c1, c2, p2)."""
    return ("c",
            SimpleNamespace(x=p1[0], y=p1[1]),
            SimpleNamespace(x=c1[0], y=c1[1]),
            SimpleNamespace(x=c2[0], y=c2[1]),
            SimpleNamespace(x=p2[0], y=p2[1]))


def test_bezier_curve_connects_two_lines():
    """L=line1 -- C=bezier-bridge -- L=line2 should form one connected graph."""
    drawings = [
        {"items": [_line((0, 0), (10, 0))], "fill": None, "rect": _rect(0, 0, 10, 1)},
        {"items": [_curve((10, 0), (10.5, -0.5), (10.5, 0.5), (11, 0))],
         "fill": None, "rect": _rect(10, -1, 11, 1)},
        {"items": [_line((11, 0), (20, 0))], "fill": None, "rect": _rect(11, 0, 20, 1)},
    ]
    graph, _ = _build_graph_from_drawings(drawings, skip_ids=set())
    start, end = _snap((0, 0)), _snap((20, 0))
    seen = {start}
    stack = [start]
    while stack:
        n = stack.pop()
        for nb in graph.get(n, ()):
            if nb not in seen:
                seen.add(nb)
                stack.append(nb)
    assert end in seen, f"bezier did not bridge: graph={dict(graph)}"


def test_trace_pin_returns_dead_end_when_path_ends_inside_device():
    """BFS that walks to a non-pin leaf node should return Endpoint(kind='dead_end')."""
    pin = {"rect": _rect(-1, -1, 1, 1),
           "wire_entries": [(0, 0)], "id": 0, "orient": "H"}
    drawings = [
        {"items": [_line((0, 0), (10, 0)), _line((10, 0), (15, 0))],
         "fill": None, "rect": _rect(0, 0, 15, 1)},
    ]
    graph, _ = _build_graph_from_drawings(drawings, skip_ids=set())
    pin_wire_nodes = {_snap((0, 0)): pin}
    ep = trace_pin(pin, graph, pin_wire_nodes)
    assert ep.kind == "dead_end", f"expected dead_end, got {ep.kind}"
    assert ep.xy == _snap((15, 0))


def test_trace_pin_returns_pin_when_endpoint_is_another_pin():
    pin_a = {"rect": _rect(-1, -1, 1, 1),
             "wire_entries": [(0, 0)], "id": 0, "orient": "H"}
    pin_b = {"rect": _rect(19, -1, 21, 1),
             "wire_entries": [(20, 0)], "id": 1, "orient": "H"}
    drawings = [
        {"items": [_line((0, 0), (20, 0))], "fill": None, "rect": _rect(0, 0, 20, 1)},
    ]
    graph, _ = _build_graph_from_drawings(drawings, skip_ids=set())
    pin_wire_nodes = {_snap((0, 0)): pin_a, _snap((20, 0)): pin_b}
    ep = trace_pin(pin_a, graph, pin_wire_nodes)
    assert ep.kind == "pin"
    assert ep.pin_id == 1
    assert ep.xy == _snap((20, 0))


def test_trace_pin_returns_none_when_isolated():
    pin = {"rect": _rect(-1, -1, 1, 1),
           "wire_entries": [(0, 0)], "id": 0, "orient": "H"}
    graph = {}
    pin_wire_nodes = {_snap((0, 0)): pin}
    ep = trace_pin(pin, graph, pin_wire_nodes)
    assert ep.kind == "none"
    assert ep.xy is None
