"""白矩形遮挡处理器：把裁块图里的无关区域涂白，输出到 image_masked/。

设计文档：docs/superpowers/specs/2026-05-27-cropped-image-masking-design.md

用法：
  # 用 mask_specs/<name>.json 跑（最常用）
  python pdf_processor/cropped_image/mask.py "9_Ext. door sensor.png"

  # CLI 直接传坐标，默认只落 image_masked/
  python pdf_processor/cropped_image/mask.py "9_Ext. door sensor.png" \
      --rect 0,0,200,150 --rect 800,600,1024,768

  # CLI 传坐标 + 持久化到 mask_specs/
  python pdf_processor/cropped_image/mask.py "9_Ext. door sensor.png" \
      --rect 0,0,200,150 --save-spec

  # 批量：image/ 下所有有 spec 的图一次性出 image_masked/
  python pdf_processor/cropped_image/mask.py --all

  # 查图尺寸（不动文件，帮你心算坐标）
  python pdf_processor/cropped_image/mask.py "9_Ext. door sensor.png" --show-size
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw

HERE = Path(__file__).parent
IMAGE_DIR = HERE / "image"                  # 裁块源图目录（不动）
MASKED_DIR = HERE / "image_masked"          # 遮挡后裁块图目录
SPEC_DIR = HERE / "mask_specs"              # 遮挡坐标 JSON 目录

EXIT_OK = 0
EXIT_ARG_ERR = 2
EXIT_FILE_ERR = 3


@dataclass(frozen=True)
class Rect:
    """遮挡矩形（像素绝对坐标，原点左上）。"""
    x1: int
    y1: int
    x2: int
    y2: int
    note: str = ""

    def validated(self) -> "Rect":
        if self.x1 >= self.x2 or self.y1 >= self.y2:
            raise ValueError(
                f"矩形非法 ({self.x1},{self.y1},{self.x2},{self.y2})："
                f"要求 x1<x2 且 y1<y2"
            )
        return self

    def clipped(self, w: int, h: int) -> "Rect":
        """越界自动 clip 到图边。clip 后若退化为零面积返回 None 等同 caller 判断。"""
        x1 = max(0, min(self.x1, w))
        y1 = max(0, min(self.y1, h))
        x2 = max(0, min(self.x2, w))
        y2 = max(0, min(self.y2, h))
        return Rect(x1, y1, x2, y2, self.note)

    def to_dict(self) -> dict:
        d = {"x1": self.x1, "y1": self.y1, "x2": self.x2, "y2": self.y2}
        if self.note:
            d["note"] = self.note
        return d


def parse_rect_arg(spec: str) -> Rect:
    """解析 --rect 'x1,y1,x2,y2' 形式。"""
    parts = spec.split(",")
    if len(parts) != 4:
        raise ValueError(f"--rect 应为 'x1,y1,x2,y2'，收到 {spec!r}")
    try:
        nums = [int(p.strip()) for p in parts]
    except ValueError as e:
        raise ValueError(f"--rect 坐标必须是整数：{spec!r}") from e
    return Rect(*nums).validated()


def load_spec(spec_path: Path) -> list[Rect]:
    """从 JSON 加载 rects 列表。"""
    data = json.loads(spec_path.read_text(encoding="utf-8"))
    rects_raw = data.get("rects") or []
    out: list[Rect] = []
    for i, r in enumerate(rects_raw):
        try:
            out.append(Rect(
                x1=int(r["x1"]), y1=int(r["y1"]),
                x2=int(r["x2"]), y2=int(r["y2"]),
                note=str(r.get("note") or ""),
            ).validated())
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError(f"{spec_path.name} rects[{i}] 非法：{e}") from e
    return out


def save_spec(spec_path: Path, image_name: str, image_size: tuple[int, int],
              rects: Iterable[Rect]) -> None:
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "image": image_name,
        "image_size": [image_size[0], image_size[1]],
        "rects": [r.to_dict() for r in rects],
    }
    spec_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def apply_mask(img: Image.Image, rects: Iterable[Rect]) -> Image.Image:
    """在 img 上画白矩形，返回新 RGB 图（不修改原图对象）。

    - RGBA 自动展平为 RGB（白底）
    - 越界 rect 自动 clip
    - clip 后退化为零面积的 rect 跳过 + warning
    """
    if img.mode == "RGBA":
        bg = Image.new("RGB", img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[3])
        out = bg
    elif img.mode != "RGB":
        out = img.convert("RGB")
    else:
        out = img.copy()

    w, h = out.size
    draw = ImageDraw.Draw(out)
    for r in rects:
        clipped = r.clipped(w, h)
        if clipped.x1 >= clipped.x2 or clipped.y1 >= clipped.y2:
            print(f"  ⚠ 跳过零面积矩形 (clip 前 {r.x1},{r.y1},{r.x2},{r.y2})",
                  file=sys.stderr)
            continue
        if (clipped.x1, clipped.y1, clipped.x2, clipped.y2) != (r.x1, r.y1, r.x2, r.y2):
            print(f"  ⚠ 矩形越界已 clip "
                  f"({r.x1},{r.y1},{r.x2},{r.y2}) → "
                  f"({clipped.x1},{clipped.y1},{clipped.x2},{clipped.y2})",
                  file=sys.stderr)
        # PIL rectangle: 包含两端点，[x1, x2-1] x [y1, y2-1]
        draw.rectangle([clipped.x1, clipped.y1, clipped.x2 - 1, clipped.y2 - 1],
                       fill=(255, 255, 255))
    return out


def mask_one(image_name: str, rects: list[Rect],
             image_dir: Path | None = None, masked_dir: Path | None = None) -> Path:
    """读 image_dir/<image_name> → 应用 rects → 写 masked_dir/<image_name>。

    image_dir / masked_dir 缺省时取模块级 IMAGE_DIR / MASKED_DIR（在调用时
    解析，便于 monkeypatch 测试覆盖）。
    """
    if image_dir is None:
        image_dir = IMAGE_DIR
    if masked_dir is None:
        masked_dir = MASKED_DIR
    src = image_dir / image_name
    if not src.exists():
        raise FileNotFoundError(f"源图不存在: {src}")
    with Image.open(src) as img:
        out = apply_mask(img, rects)
    masked_dir.mkdir(parents=True, exist_ok=True)
    dst = masked_dir / image_name
    out.save(dst, format="PNG")
    return dst


def list_specs(spec_dir: Path | None = None) -> list[Path]:
    if spec_dir is None:
        spec_dir = SPEC_DIR
    if not spec_dir.exists():
        return []
    return sorted(spec_dir.glob("*.json"))


def spec_path_for(image_name: str, spec_dir: Path | None = None) -> Path:
    if spec_dir is None:
        spec_dir = SPEC_DIR
    return spec_dir / (Path(image_name).stem + ".json")


def cmd_show_size(image_name: str) -> int:
    src = IMAGE_DIR / image_name
    if not src.exists():
        print(f"源图不存在: {src}", file=sys.stderr)
        return EXIT_FILE_ERR
    with Image.open(src) as img:
        w, h = img.size
    print(f"{image_name}: {w} x {h} (W x H)")
    return EXIT_OK


def cmd_all() -> int:
    """批量：所有 mask_specs/*.json 对应的图都 mask 一遍。"""
    specs = list_specs()
    if not specs:
        print(f"{SPEC_DIR} 下没有 *.json", file=sys.stderr)
        return EXIT_FILE_ERR
    ok = 0
    for sp in specs:
        image_name = sp.stem + ".png"
        try:
            rects = load_spec(sp)
            dst = mask_one(image_name, rects)
            print(f"  ✓ {image_name}: {len(rects)} 矩形 → {dst}")
            ok += 1
        except (FileNotFoundError, ValueError) as e:
            print(f"  ✗ {image_name}: {e}", file=sys.stderr)
    print(f"\n完成: {ok}/{len(specs)} 张")
    return EXIT_OK if ok == len(specs) else EXIT_FILE_ERR


def cmd_one(image_name: str, cli_rects: list[Rect], save_spec_flag: bool) -> int:
    """单图入口：CLI 给了 --rect 优先，否则读 spec 文件。"""
    src = IMAGE_DIR / image_name
    if not src.exists():
        print(f"源图不存在: {src}", file=sys.stderr)
        return EXIT_FILE_ERR

    if cli_rects:
        rects = cli_rects
        if save_spec_flag:
            with Image.open(src) as img:
                size = img.size
            sp = spec_path_for(image_name)
            save_spec(sp, image_name, size, rects)
            print(f"  ✓ spec 已存: {sp}")
    else:
        sp = spec_path_for(image_name)
        if not sp.exists():
            print(f"spec 不存在: {sp}\n"
                  f"先用 --rect x1,y1,x2,y2 [--save-spec] 试一下", file=sys.stderr)
            return EXIT_ARG_ERR
        try:
            rects = load_spec(sp)
        except ValueError as e:
            print(f"spec 解析失败: {e}", file=sys.stderr)
            return EXIT_ARG_ERR

    if not rects:
        print(f"⚠ 没有任何矩形（spec 为空），输出图等于原图", file=sys.stderr)

    dst = mask_one(image_name, rects)
    print(f"  ✓ {image_name}: {len(rects)} 矩形 → {dst}")
    return EXIT_OK


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="白矩形遮挡处理器（裁块图无关区域涂白）",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("image", nargs="?", help="image/ 下的 png 文件名")
    p.add_argument("--rect", action="append", default=[],
                   metavar="x1,y1,x2,y2",
                   help="遮挡矩形坐标（可重复传多次）")
    p.add_argument("--save-spec", action="store_true",
                   help="把这次的 --rect 写到 mask_specs/<name>.json")
    p.add_argument("--all", action="store_true",
                   help="批量：所有 mask_specs/*.json 对应的图都跑")
    p.add_argument("--show-size", action="store_true",
                   help="只打印图尺寸，不动文件")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

    if args.all:
        if args.image or args.rect:
            print("--all 与 image/--rect 互斥", file=sys.stderr)
            return EXIT_ARG_ERR
        return cmd_all()

    if not args.image:
        print("缺图名（或用 --all）", file=sys.stderr)
        return EXIT_ARG_ERR

    if args.show_size:
        return cmd_show_size(args.image)

    try:
        cli_rects = [parse_rect_arg(s) for s in args.rect]
    except ValueError as e:
        print(f"--rect 解析失败: {e}", file=sys.stderr)
        return EXIT_ARG_ERR

    if args.save_spec and not cli_rects:
        print("--save-spec 需要配合 --rect 使用", file=sys.stderr)
        return EXIT_ARG_ERR

    try:
        return cmd_one(args.image, cli_rects, save_spec_flag=args.save_spec)
    except FileNotFoundError as e:
        print(str(e), file=sys.stderr)
        return EXIT_FILE_ERR


if __name__ == "__main__":
    sys.exit(main())
