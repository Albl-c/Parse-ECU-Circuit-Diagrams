"""mark_empty: terminate L3 with an 'empty / unresolvable' verdict."""
from core.pipeline.registry import register_tool


_SCHEMA = {
    "type": "object",
    "properties": {
        "reason": {"type": "string",
                   "description": "Why this pin is empty or unresolvable, "
                                  "e.g. 'wire ends in unlabeled junction box'."},
    },
    "required": ["reason"],
}


@register_tool(name="mark_empty",
               description="TERMINATING. Declare the pin has no resolvable external device. "
                           "Use when wire physically does not reach any device, "
                           "or after exhausting all reasonable recrops.",
               input_schema=_SCHEMA)
def execute(args: dict, ctx) -> dict:
    return {
        "__terminate__": True,
        "verdict": {
            "source": "l3",
            "connected": False,
            "device_type": None,
            "reason": args["reason"],
        },
    }
