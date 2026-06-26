# pdfs/truth_table/

Excel → GT JSON 工作目录。供 `dcu_wiring_extract.pipeline.eval.compare_to_truth` 直接对照。

## 内容

- `convert.py` — 转换脚本（源自 `test/ground_truth/loader.py`，改用 `rglob` 在 `pdfs/` 递归找 PNG/PDF）
- `source.xlsx` — 当前 Excel（旧版备份，新版传入后覆盖即可）
- `gt/*.json` — 转换产物，11 个 sheet 的 GT（先从 `test/ground_truth/truth_table/` 原样拷过来）

## 用法

```bash
cd pdfs/truth_table
python convert.py source.xlsx --out ./gt/
# 自定义图片查找根目录：
python convert.py new.xlsx --out ./gt/ --archived-dir /path/to/images
# 图片还没就位时跳过文件名反查：
python convert.py new.xlsx --out ./gt/ --allow-missing-image
```

## 输出 schema

每个 sheet 一个 `{sheet_id}.json`：

```json
{
  "image": "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png",
  "sheet": "1",
  "rows": [
    {"ECU_Type": "DCU", "Interface": "Heater",
     "Device_Type": "...", "Connector": "X305_3", "Index": ""}
  ]
}
```

`image` 字段是反查到的 PNG/PDF 文件名（仅 basename）。Header 必须严格等于
`ECU_Type, Interface, Device_Type, Connector, Index`，否则报错。
