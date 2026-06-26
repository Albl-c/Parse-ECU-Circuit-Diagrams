"""Crop PNG around a PDF-coord point and draw a red anchor for Opus."""
from __future__ import annotations

from pathlib import Path
from typing import Optional

from PIL import Image, ImageDraw


DEFAULT_PAD_PX = 400
ANCHOR_RADIUS_PX = 28
ANCHOR_LINE_WIDTH = 4
ANCHOR_CIRCLE_WIDTH = 8


def crop_with_anchor(
    png_img: Image.Image,
    scale: float,
    center_xy_pdf: tuple[float, float],
    pad: int = DEFAULT_PAD_PX,
    out_path: Optional[Path] = None,
) -> Image.Image:
    """Crop `png_img` around the PNG-projection of a PDF point, mark with red.

    - `scale`: PNG pixels per PDF point (== png_w / pdf_w_pt).
    - `pad`: half-window in PNG pixels.
    - Anchor (red circle + crosshair) is drawn at the cropped center.
    - If the center is near an edge, the crop is clamped (asymmetric).
    """
    cx = center_xy_pdf[0] * scale
    cy = center_xy_pdf[1] * scale
    x0 = max(0, int(cx - pad))
    y0 = max(0, int(cy - pad))
    x1 = min(png_img.size[0], int(cx + pad))
    y1 = min(png_img.size[1], int(cy + pad))
    crop = png_img.crop((x0, y0, x1, y1)).copy()
    draw = ImageDraw.Draw(crop)
    ax, ay = cx - x0, cy - y0
    r = ANCHOR_RADIUS_PX
    draw.ellipse((ax - r, ay - r, ax + r, ay + r), fill="red")
    draw.line((ax - r * 3, ay, ax + r * 3, ay),
              fill="red", width=ANCHOR_LINE_WIDTH)
    draw.line((ax, ay - r * 3, ax, ay + r * 3),
              fill="red", width=ANCHOR_LINE_WIDTH)
    if out_path is not None:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        crop.save(out_path)
    return crop
