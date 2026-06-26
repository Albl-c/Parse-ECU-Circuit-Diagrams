"""crop_with_anchor — center-based crop + red anchor + PDF→PNG scale."""
from pathlib import Path

from PIL import Image

from core.pipeline.core.pdf_png_crop import crop_with_anchor


def _make_white(w, h, path):
    Image.new("RGB", (w, h), (255, 255, 255)).save(path)


def test_crop_centered_at_pdf_point(tmp_path):
    src = tmp_path / "src.png"
    _make_white(1000, 1000, src)
    img = Image.open(src).convert("RGB")
    out = tmp_path / "crop.png"
    crop = crop_with_anchor(img, scale=2.0, center_xy_pdf=(100, 100),
                            pad=50, out_path=out)
    assert crop.size == (100, 100)
    assert out.exists()


def test_crop_clamps_at_image_edge(tmp_path):
    src = tmp_path / "src.png"
    _make_white(400, 400, src)
    img = Image.open(src).convert("RGB")
    crop = crop_with_anchor(img, scale=1.0, center_xy_pdf=(5, 5),
                            pad=50, out_path=None)
    assert crop.size == (55, 55)


def test_crop_draws_red_anchor(tmp_path):
    src = tmp_path / "src.png"
    _make_white(200, 200, src)
    img = Image.open(src).convert("RGB")
    crop = crop_with_anchor(img, scale=1.0, center_xy_pdf=(100, 100),
                            pad=50, out_path=None)
    pixels = list(crop.getdata())
    has_red = any(r > 200 and g < 80 and b < 80 for r, g, b in pixels)
    assert has_red, "expected red anchor pixels on the crop"
