"""R2: Opus replied with a device string that contains an X-code (diff_value)."""
import re
from typing import Optional

from core.pipeline.registry import register_rule
from core.pipeline.types import L1Result


XCODE_RE = re.compile(r"X\d{3}")


@register_rule(id="R2_endpoint_contains_xcode",
               description="device_type contains literal X\\d{3} (likely connector echo)")
def trigger(l1: L1Result) -> Optional[str]:
    if l1.device_type and XCODE_RE.search(l1.device_type):
        return f"xcode in device_type: {l1.device_type!r}"
    return None
