"""R1: BFS starts isolated or terminates with no endpoint at all."""
from typing import Optional

from core.pipeline.registry import register_rule
from core.pipeline.types import L1Result


@register_rule(id="R1_bfs_dead",
               description="start_degree==0 or endpoint_kind=='none'")
def trigger(l1: L1Result) -> Optional[str]:
    if l1.start_degree == 0:
        return "start_degree=0"
    if l1.endpoint.kind == "none":
        return "endpoint_kind=none"
    return None
