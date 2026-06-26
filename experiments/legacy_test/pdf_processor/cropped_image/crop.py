"""图片裁剪工具——用于手动指定区域、无损裁剪原图。

用法：
    1. 在 SOURCE_IDS 里写要裁哪些原图（用 archived/ 里 png 的开头数字 ID）
    2. 在 CROPS_TEMPLATE 里改/加坐标，每个 key 是裁块名后缀（最终文件名为 "<ID>_<后缀>.png"）
    3. 在项目根跑：python pdf_processor/cropped_image/crop.py
    4. 产物 PNG 落在 pdf_processor/cropped_image/image/ 下，文件名形如 3_Illumination.png

坐标系（PIL 约定）：
    原点 (0, 0) 在图片【左上角】
    x 向右递增（= 列号），y 向下递增（= 行号）
    元组写法：(left, top, right, bottom)
        left   ：要裁的区域【最左】那一列的 x（包含）
        top    ：要裁的区域【最上】那一行的 y（包含）
        right  ：要裁的区域【最右】那一列的 x（不包含，比末列 +1）
        bottom ：要裁的区域【最下】那一行的 y（不包含，比末行 +1）
    所以：宽度 = right - left, 高度 = bottom - top
    全部用整数像素。
运行
 cd pdf_processor/cropped_image
  python crop.py

   cd /home/chenxinyu/cl/test
  source venv/bin/activate
  python pdf_processor/cropped_image/crop.py
"""
from pathlib import Path
from PIL import Image

# ============================================================
# 改这里
# ============================================================

# 要裁的原图 ID 列表（对应 archived/ 里 png 文件名开头的数字）
SOURCE_IDS = [3, 5, 7, 9]

# 每个 ID 都套用一遍这个模板；最终文件名 = "<ID>_<key>.png"
CROPS_TEMPLATE = {
    'Illumination':       (2400,  300, 6500, 1600),
    'Ext. door sensor':   (5000,  100, 6500, 4000),
}

# ============================================================
# 下面一般不用改
# ============================================================

ARCHIVED_DIR = Path(__file__).resolve().parents[1] / "archived"   # pdf_processor/archived/
OUT_DIR = Path(__file__).parent / "image"                          # cropped_image/image/ —— 裁块产物


def _resolve_source(source_id: int) -> Path:
    """按开头数字 ID 在 archived/ 里找唯一匹配的 png。"""
    matches = sorted(ARCHIVED_DIR.glob(f"{source_id}_*.png"))
    if not matches:
        raise FileNotFoundError(f"archived/ 里没找到以 '{source_id}_' 开头的 png")
    if len(matches) > 1:
        names = ", ".join(p.name for p in matches)
        raise RuntimeError(f"archived/ 里 '{source_id}_' 开头的 png 不唯一: {names}")
    return matches[0]


def crop_one_source(source_id: int) -> None:
    src = _resolve_source(source_id)
    im = Image.open(src)
    W, H = im.size
    print(f"\n原图[{source_id}]: {src.name}  尺寸: {W} x {H}")

    for suffix, box in CROPS_TEMPLATE.items():
        l, t, r, b = box
        if not (0 <= l < r <= W and 0 <= t < b <= H):
            print(f"  [跳过] {suffix}: 坐标越界 {box}（图宽={W}, 图高={H}）")
            continue
        crop = im.crop(box)
        cw, ch = crop.size
        mpx = cw * ch / 1_000_000
        out = OUT_DIR / f"{source_id}_{suffix}.png"
        crop.save(out)
        print(f"  [OK] {source_id}_{suffix}: {cw} x {ch} ({mpx:.2f} M px)  ->  {out.name}")


def main() -> None:
    if not ARCHIVED_DIR.exists():
        raise FileNotFoundError(f"archived 目录不存在: {ARCHIVED_DIR}")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if not SOURCE_IDS:
        print("SOURCE_IDS 是空的，没东西可裁。")
        return
    if not CROPS_TEMPLATE:
        print("CROPS_TEMPLATE 是空的，没东西可裁。")
        return

    for sid in SOURCE_IDS:
        try:
            crop_one_source(sid)
        except (FileNotFoundError, RuntimeError) as e:
            print(f"  [跳过 ID={sid}] {e}")


if __name__ == "__main__":
    main()
