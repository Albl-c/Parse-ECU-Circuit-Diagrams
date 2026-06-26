"""recrop: redo a PDF→PNG crop at a different center / pad."""
from __future__ import annotations

from pathlib import Path

from core.pipeline.core.pdf_png_crop import crop_with_anchor
from core.pipeline.registry import register_tool


_SCHEMA = {
    "type": "object",
    "properties": {
        "center_xy_pdf": {
            "type": "array",
            "items": {"type": "number"},
            "minItems": 2, "maxItems": 2,
            "description": "PDF point coordinates (pt). Use endpoint_xy from L1 metrics as starting reference.",
        },
        "pad": {"type": "integer", "minimum": 200, "maximum": 1500,
                "description": "Half-window in PNG pixels. 400 = tight, 700 = default, 1200 = wide view."},
        "crop_id": {"type": "string",
                    "description": "Short slug to address this crop later (e.g. 'wider_view')."},
        "purpose": {"type": "string",
                    "description": "Why this recrop — recorded in trace."},
    },
    "required": ["center_xy_pdf", "pad", "crop_id"],
}


@register_tool(name="recrop",
               description="Re-crop the PNG around a PDF point with custom pad. "
                           "Use to widen the view, shift focus, or zoom in. "
                           "Subsequent ask_opus_again calls can target this crop_id.",
               input_schema=_SCHEMA)
def execute(args: dict, ctx) -> dict:
    if ctx.png_img is None:
        return {"error": "no_png_available"}
    cx, cy = args["center_xy_pdf"]
    pad = args["pad"]
    crop_id = args["crop_id"]
    crop_dir = ctx.out_dir / "artifacts" / ctx.pdf_stem / ctx._current_pin_slug
    crop_dir.mkdir(parents=True, exist_ok=True)
    out = crop_dir / f"l3_{crop_id}.png"
    crop_with_anchor(ctx.png_img, ctx.scale_png_per_pt,
                     center_xy_pdf=(cx, cy), pad=pad, out_path=out)
    return {"crop_id": crop_id, "path": str(out),
            "size_px": [pad * 2, pad * 2],
            "purpose": args.get("purpose", "")}
