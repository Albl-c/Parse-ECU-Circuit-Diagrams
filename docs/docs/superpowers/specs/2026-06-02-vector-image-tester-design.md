# Vector + Image Device-Type Tester (设计稿)

日期：2026-06-02
作者：chenxinyu (with Claude)
状态：草案，等用户确认

---

## 目标

写一个测试程序，对 `pdfs/MD90 P-fit/archived - Copy/` 下 `1/2/3/5_*.pdf`
四份 PDF 跑一条新的链路：

- **结构信息**（ECU type / interface 名 / connector / pin 编号）走 `wiring_extractor`
  的 PDF 矢量解析
- **device_type 文本**走"端点坐标 → 在对应 PNG 上裁小图 → Claude Opus 4.7"
  这条路径
- 输出与 `test/ground_truth/truth_table/{N}.json` 对比，复用 `test/scorer` 算
  P/R/F1，验证矢量 + 图片混合方案 vs 纯图片 L2 的差距

非目标：

- 不动 `wiring_extractor`（trace.py 的 `_nearest_device_text` 留作 fallback，
  本测试程序不依赖它的 device_text 输出）
- 不动 `l2_tester` / `scorer`，只新增一个并列模块
- 不跑 4 / 6+ 开头 PDF，本轮范围只是 `^[1235]_` 四份

---

## 模块布局

新建 `test/vector_image_tester/`：

```
test/vector_image_tester/
  __init__.py
  runner.py          # CLI 入口：扫 PDF → 跑流水线 → 写 raw.json → 调 scorer
  pipeline.py        # 单份 PDF 的核心流程（vector → endpoint → crop → claude → rows）
  crop.py            # PDF pt → PNG px 坐标换算 + 裁图（带动态 padding）
  device_prompt.py   # device_type 专用短 prompt（基于 v13 字段定义）
```

---

## 数据流（单份 PDF）

1. `parser.parse_pdf(pdf)` → IR（text_spans / wires / pin_polygons / pin_rects ...）
2. `classify.classify(ir)` → entities（ECU + connectors 含 pin index + interface_name）
3. `graph.build_graph(ir, ent)` → networkx Graph
4. 对每个 pin 节点跑一次自定义 BFS（**类似 `trace_pin` 但只返回端点 node id**，
   不做 `_nearest_device_text`，因为我们要自己拿坐标）。状态语义沿用 `trace.py`：
   - `success` → 留下端点 `position`
   - `pin_to_pin` / `no_device_reached` → 跳过，进 notes
5. 把端点 PDF pt 坐标 `(x_pt, y_pt)` 换成 PNG 像素：
   - **实际 zoom 动态算**：`zoom_x = png_width / pdf_page_width`，`zoom_y = png_height / pdf_page_height`（两者应相近）
   - PDF 页宽高从 `fitz.open(pdf)[0].rect` 拿
   - 这样无论 PNG 是 150/300/600 DPI 都自适应；不再硬编码 300/72
6. 在 `test/pdf_processor/archived/{N}_*.png`（按前导数字匹配）上裁出
   `[x_px - pad, y_px - pad, x_px + pad, y_px + pad]` 的方形 PIL crop
   - **动态 padding 策略**：
     1. 首次 pad=400，调 Claude
     2. 若返回值为空字符串 / `null` / `"unknown"` / `"未识别"`，pad=800 重试
     3. 仍空 → 该 pin 进 notes，标 `device_lookup_failed: 空回复`
   - 裁切超出图边界时按 PIL 默认行为截到边
7. 把 crop（base64 PNG）+ device-type 短 prompt 发给 Claude（`ClaudeAPI.analyze_image`）
8. 解析 Claude 返回（期待裸字符串或 `{"device_type": "..."}`），拼出一条 row：

   ```json
   {
     "ECU_Type": entities.ecu.type,
     "Interface": pin.interface_name,
     "Device_Type": <claude 文本>,
     "Connector": f"{connector.name}_{pin.index}",
     "Index": ""
   }
   ```

9. 整张图汇总 `interfaces: [...]` + `notes: "..."`，附 `image: "{N}_*.png"`、
   `sheet: "{N}"`，与 `l2_tester` 的 `raw_json` 形状一致，方便 scorer 直接吃

---

## device_type 短 prompt

放在 `device_prompt.py` 里，内容大致：

```
下面这张裁图来自 ECU 接线图。裁图中心位置（约方框正中）附近有一根接线
的末端，连接到一个外设标签。

请按下面规则**原样摘录**该外设的 device_type 文本（不要翻译、不要重排序）：

- 一般包含名称（如 `RC top light primary light`、`FC door sensor R / Down`）
- 紧跟在名称后的电气信息（如 `TL17, 700mA, 6W`）写在英文括号里附在后面
- 完整示例：`RC top light primary light (TL17, 700mA, 6W)`

若中心位置看不到清晰的外设标签，返回空字符串。

只输出一行，**不要 JSON、不要 markdown、不要解释**。
```

device_prompt 字面常量与 v13 prompt 的 `device_type` 规则保持一致（v13 段落
原文复用），保证 device_type 字面风格统一。

> 备注：v13 prompt 本身是整图全字段任务，**不适合直接用于裁图**——它会让模型
> 试图列出所有 interface。我们这里只取 v13 中 `device_type` 字段的定义片段
> 重新组装成一段单字段指令。

---

## raw.json 形状

为了让 `scorer.score_run` 不改一行就能消费，输出复用 `l2_tester.runner.run`
的列表结构：

```json
[
  {
    "image": "1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.png",
    "image_path": "<abs>/1_*.pdf",
    "prompt_version": "v13",
    "overall_success": true,
    "elapsed": 12.3,
    "api_error": null,
    "validation_error": null,
    "parsed_data": {
      "interfaces": [ { "ecu_type": "DCU", "interface": "Heater", ... }, ... ],
      "notes": "X305_2 trace 失败; X304_9 device_lookup_failed: 空回复"
    },
    "raw": { ... }
  },
  ...
]
```

> 注：`scorer.rename_keys` 会按 `prompts/v13/meta.yaml` 的 `output_schema`
> 把小写字段名（`ecu_type` 等）换成 canonical（`ECU_Type` 等），所以
> `interfaces` 里我们写小写字段就行。

---

## CLI

```
python -m test.vector_image_tester.runner \
    [--pdf-dir "pdfs/MD90 P-fit/archived - Copy"] \
    [--png-dir test/pdf_processor/archived] \
    [--gt-dir test/ground_truth/truth_table] \
    [--prompt v13] \
    [--filter '^[1235]_'] \
    [--out test/result/vector_image_{ts}/]
```

默认值即上述四个目录 + 前导数字过滤 `^[1235]_`。

输出：

- `test/result/vector_image_{ts}/raw.json`
- `test/result/vector_image_{ts}/eval.json`（scorer 算的）
- `test/result/vector_image_{ts}/crops/{sheet_id}/{connector}_{pin}.png`（裁图归档，便于复盘）

---

## 失败 pin 处理

- BFS 状态 ≠ success → 跳过，notes 加 `{connector}_{pin} trace 失败: {reason}`
- Claude 两次都返回空 → 跳过，notes 加 `{connector}_{pin} device_lookup_failed: 空回复`
- Claude API 报错（重试后仍失败）→ 跳过，notes 加 `{connector}_{pin} claude_error: {msg}`
- 跳过的 pin 不会出现在 rows 里，scorer 视作 recall 损失

---

## 与现有代码的接口

- 直接 import `wiring_extractor.parser.parse_pdf` / `classify.classify` /
  `graph.build_graph`（已是 package）
- 自己写一个 `_bfs_to_endpoint(g, pin_node)` —— 拷贝 `trace.trace_pin` 的
  BFS 主体，去掉 `_nearest_device_text` 调用，返回 `(status, end_node, position)`
- 调用 `l2_tester.api_client.ClaudeAPI`，复用 stream/重试机制
- 调用 `scorer.score.score_run`，传 `raw_path / gt_dir / version="v13" / run_id`

---

## 测试 & 验收

- 运行后 `test/result/vector_image_{ts}/eval.json` 存在
- overall F1 至少不低于现有 v13 纯 L2 baseline（仅作 sanity check，不是硬指标）
- 4 份 PDF 都跑完，notes 里若有失败 pin 清单可看出哪条 trace 出问题

---

## 风险 / 已知坑

1. **端点位置不一定贴着 device 标签**：原 `_nearest_device_text` 是用 text span
   的中心点 KDTree。裁图中心若是导线终点（而非标签中心），可能要更大 padding。
   memory 里有"padding≥600"经验，所以若实测 pad=400 失败率高，把初始值上调到 600。
2. **多 pin 共享同一终点**：BFS 可能让多个 pin 收敛到同一个端点节点 → 同一
   crop 会被裁多次。可加缓存（key=end_node id）减少 Claude 调用。
3. **PDF/PNG 文件名前导数字匹配**：按前导数字 + 通配 stem 匹配（取
   `test/pdf_processor/archived/{N}_*.png` 首个匹配项）。已抽样确认 1/2/3/5
   的 PDF 对应 PNG 都存在且唯一。
