"""遮挡处理器单测：tests/test_mask.py。"""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from PIL import Image

from pdf_processor.cropped_image import mask as M


# ----- 小工具 -----

def _make_red_png(path: Path, w: int = 100, h: int = 80) -> None:
    Image.new("RGB", (w, h), (255, 0, 0)).save(path, format="PNG")


def _make_rgba_png(path: Path, w: int = 100, h: int = 80) -> None:
    Image.new("RGBA", (w, h), (255, 0, 0, 255)).save(path, format="PNG")


def _all_white(img: Image.Image, box: tuple[int, int, int, int]) -> bool:
    crop = img.crop(box).convert("RGB")
    pixels = list(crop.getdata())
    return all(p == (255, 255, 255) for p in pixels)


def _all_red(img: Image.Image, box: tuple[int, int, int, int]) -> bool:
    crop = img.crop(box).convert("RGB")
    pixels = list(crop.getdata())
    return all(p == (255, 0, 0) for p in pixels)


# ----- Rect 校验 -----

def test_rect_validated_rejects_x1_ge_x2():
    with pytest.raises(ValueError, match="要求 x1<x2"):
        M.Rect(50, 0, 50, 10).validated()


def test_rect_validated_rejects_y1_ge_y2():
    with pytest.raises(ValueError, match="要求 x1<x2"):
        M.Rect(0, 10, 10, 5).validated()


def test_rect_clipped_in_bounds_unchanged():
    r = M.Rect(10, 20, 30, 40)
    assert r.clipped(100, 80) == M.Rect(10, 20, 30, 40)


def test_rect_clipped_clips_negative_and_overflow():
    r = M.Rect(-10, -20, 200, 200)
    assert r.clipped(100, 80) == M.Rect(0, 0, 100, 80)


# ----- parse_rect_arg -----

def test_parse_rect_arg_ok():
    assert M.parse_rect_arg("1,2,3,4") == M.Rect(1, 2, 3, 4)


def test_parse_rect_arg_wrong_count():
    with pytest.raises(ValueError, match="x1,y1,x2,y2"):
        M.parse_rect_arg("1,2,3")


def test_parse_rect_arg_non_int():
    with pytest.raises(ValueError, match="必须是整数"):
        M.parse_rect_arg("1,2,3,x")


# ----- apply_mask -----

def test_apply_mask_single_rect_pixels_white(tmp_path):
    img_path = tmp_path / "in.png"
    _make_red_png(img_path, 100, 80)
    with Image.open(img_path) as img:
        out = M.apply_mask(img, [M.Rect(10, 20, 30, 40)])
    assert _all_white(out, (10, 20, 30, 40))
    assert _all_red(out, (0, 0, 100, 20))  # 上方未动


def test_apply_mask_multiple_rects(tmp_path):
    img_path = tmp_path / "in.png"
    _make_red_png(img_path, 100, 80)
    rects = [M.Rect(0, 0, 20, 20), M.Rect(80, 60, 100, 80)]
    with Image.open(img_path) as img:
        out = M.apply_mask(img, rects)
    assert _all_white(out, (0, 0, 20, 20))
    assert _all_white(out, (80, 60, 100, 80))
    assert _all_red(out, (30, 30, 70, 50))


def test_apply_mask_clips_oob(tmp_path):
    img_path = tmp_path / "in.png"
    _make_red_png(img_path, 50, 50)
    with Image.open(img_path) as img:
        out = M.apply_mask(img, [M.Rect(-10, -10, 100, 100)])
    # clip 后等同覆盖整张图
    assert _all_white(out, (0, 0, 50, 50))


def test_apply_mask_rgba_input_to_rgb_output(tmp_path):
    img_path = tmp_path / "in.png"
    _make_rgba_png(img_path, 60, 40)
    with Image.open(img_path) as img:
        out = M.apply_mask(img, [M.Rect(5, 5, 15, 15)])
    assert out.mode == "RGB"
    assert _all_white(out, (5, 5, 15, 15))


# ----- spec IO -----

def test_load_spec_roundtrip(tmp_path):
    sp = tmp_path / "x.json"
    M.save_spec(sp, "x.png", (100, 80), [M.Rect(1, 2, 3, 4, note="hi")])
    rects = M.load_spec(sp)
    assert rects == [M.Rect(1, 2, 3, 4, note="hi")]
    data = json.loads(sp.read_text(encoding="utf-8"))
    assert data["image"] == "x.png"
    assert data["image_size"] == [100, 80]
    assert data["rects"][0]["note"] == "hi"


def test_load_spec_rejects_invalid_rect(tmp_path):
    sp = tmp_path / "x.json"
    sp.write_text(json.dumps({
        "image": "x.png",
        "rects": [{"x1": 10, "y1": 0, "x2": 10, "y2": 5}],  # x1==x2
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="rects\\[0\\]"):
        M.load_spec(sp)


# ----- mask_one (file IO) -----

def test_mask_one_writes_to_masked_dir(tmp_path):
    src_dir = tmp_path / "image"
    dst_dir = tmp_path / "image_masked"
    src_dir.mkdir()
    _make_red_png(src_dir / "a.png", 40, 30)
    dst = M.mask_one("a.png", [M.Rect(0, 0, 10, 10)],
                     image_dir=src_dir, masked_dir=dst_dir)
    assert dst == dst_dir / "a.png"
    with Image.open(dst) as out:
        assert _all_white(out, (0, 0, 10, 10))


def test_mask_one_missing_source(tmp_path):
    with pytest.raises(FileNotFoundError):
        M.mask_one("nope.png", [], image_dir=tmp_path, masked_dir=tmp_path)


# ----- CLI main() -----

@pytest.fixture
def cli_env(tmp_path, monkeypatch):
    """把模块级常量 IMAGE_DIR/MASKED_DIR/SPEC_DIR 指到 tmp_path 子目录。"""
    img = tmp_path / "image"; img.mkdir()
    msk = tmp_path / "image_masked"
    spc = tmp_path / "mask_specs"
    monkeypatch.setattr(M, "IMAGE_DIR", img)
    monkeypatch.setattr(M, "MASKED_DIR", msk)
    monkeypatch.setattr(M, "SPEC_DIR", spc)
    return tmp_path, img, msk, spc


def test_cli_rect_only_writes_image_not_spec(cli_env, capsys):
    _, img, msk, spc = cli_env
    _make_red_png(img / "a.png", 40, 30)
    rc = M.main(["a.png", "--rect", "0,0,10,10"])
    assert rc == M.EXIT_OK
    assert (msk / "a.png").exists()
    assert not spc.exists() or not (spc / "a.json").exists()


def test_cli_rect_save_spec_writes_both(cli_env):
    _, img, msk, spc = cli_env
    _make_red_png(img / "a.png", 40, 30)
    rc = M.main(["a.png", "--rect", "0,0,10,10", "--save-spec"])
    assert rc == M.EXIT_OK
    assert (msk / "a.png").exists()
    assert (spc / "a.json").exists()
    data = json.loads((spc / "a.json").read_text(encoding="utf-8"))
    assert data["rects"] == [{"x1": 0, "y1": 0, "x2": 10, "y2": 10}]
    assert data["image_size"] == [40, 30]


def test_cli_spec_only_reads_existing_spec(cli_env):
    _, img, msk, spc = cli_env
    _make_red_png(img / "a.png", 40, 30)
    spc.mkdir(parents=True)
    M.save_spec(spc / "a.json", "a.png", (40, 30), [M.Rect(0, 0, 10, 10)])
    rc = M.main(["a.png"])
    assert rc == M.EXIT_OK
    assert (msk / "a.png").exists()


def test_cli_no_rect_no_spec_fails(cli_env, capsys):
    _, img, msk, spc = cli_env
    _make_red_png(img / "a.png", 40, 30)
    rc = M.main(["a.png"])
    assert rc == M.EXIT_ARG_ERR
    assert "spec 不存在" in capsys.readouterr().err


def test_cli_show_size(cli_env, capsys):
    _, img, _, _ = cli_env
    _make_red_png(img / "a.png", 123, 45)
    rc = M.main(["a.png", "--show-size"])
    assert rc == M.EXIT_OK
    out = capsys.readouterr().out
    assert "123 x 45" in out


def test_cli_save_spec_without_rect_rejected(cli_env, capsys):
    _, img, _, _ = cli_env
    _make_red_png(img / "a.png", 40, 30)
    rc = M.main(["a.png", "--save-spec"])
    assert rc == M.EXIT_ARG_ERR
    assert "--save-spec 需要配合 --rect" in capsys.readouterr().err


def test_cli_missing_image_arg(cli_env, capsys):
    rc = M.main([])
    assert rc == M.EXIT_ARG_ERR
    assert "缺图名" in capsys.readouterr().err


def test_cli_all_batch(cli_env, capsys):
    _, img, msk, spc = cli_env
    _make_red_png(img / "a.png", 40, 30)
    _make_red_png(img / "b.png", 40, 30)
    spc.mkdir(parents=True)
    M.save_spec(spc / "a.json", "a.png", (40, 30), [M.Rect(0, 0, 10, 10)])
    M.save_spec(spc / "b.json", "b.png", (40, 30), [M.Rect(20, 0, 30, 10)])
    rc = M.main(["--all"])
    assert rc == M.EXIT_OK
    assert (msk / "a.png").exists()
    assert (msk / "b.png").exists()
