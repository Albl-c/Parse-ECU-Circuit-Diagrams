"""mark_connected: terminate L3 with a 'connected' verdict."""
from core.pipeline.registry import register_tool


_SCHEMA = {
    "type": "object",
    "properties": {
        "device_type": {"type": "string",
                        "description": "Verbatim device name + spec in parens, "
                                       "e.g. 'RC top light primary light (TL17, 700mA, 6W)'."},
        "reason": {"type": "string",
                   "description": "Short justification: which crop showed which evidence."},
    },
    "required": ["device_type", "reason"],
}


@register_tool(name="mark_connected",
               description="TERMINATING. Declare the pin is connected to a specific external device. "
                           "Call this only after visually confirming the wire reaches the device body.",
               input_schema=_SCHEMA)
def execute(args: dict, ctx) -> dict:
    return {
        "__terminate__": True,
        "verdict": {
            "source": "l3",
            "connected": True,
            "device_type": args["device_type"],
            "reason": args["reason"],
        },
    }
