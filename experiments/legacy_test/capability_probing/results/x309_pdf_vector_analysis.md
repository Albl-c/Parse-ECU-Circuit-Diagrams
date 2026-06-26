# X309 PDF 矢量层接线解析

- 数据源：`claude/1_(2024-020) MD90 P-Fit Wiring_Value 1_4D_A11.pdf`（1 页，矢量，1584 × 1224 pt）
- 方法：PyMuPDF `get_drawings()` 取 path，按起点 = X309 pin 尖端筛选，沿 polyline 走到终点，匹配对端 sensor pin 坐标。**无视觉追线，无猜测。**
- 关键发现：PDF 矢量层文本里**没有 sensor 名字**（"RC door switch L" 等是嵌入栅格图），sensor 名字按布局对照 `pdf_processor/cropped_image/image/1_Ext. door sensor.png` 推断。

## X309 非空 pin（5 个）

| pin | 标签 | PDF pt 中心 | 出线？ |
|----|------|------------|--------|
| 1 | VCC   | (1236.1, 588.1) | ✗ 无 |
| 2 | GND   | (1243.6, 588.1) | ✓ |
| 3 | SIG 2 | (1252.6, 588.0) | ✓ |
| 4 | SIG 3 | (1260.7, 588.1) | ✓ |
| 5 | SIG 4 | (1268.7, 588.1) | ✓ |
| 6 | SIG 5 | (1276.7, 588.0) | ✓ |
| 7 | SIG 6 | (1285.2, 588.0) | ✗ 无 |

> **VCC 和 SIG 6 在 PDF drawing 列表里没有任何以其尖端为起点的 stroke path** ⇒ 客观确认为空。

## 4 个 sensor 在 PDF 中的位置

每个 sensor 3 个 pin：out (pin 1, 最右) · GND (pin 2, 中) · GND (pin 3, 最左)。

| 位置 | sensor 名 (按 PNG 标注) | out 中心 | GND(2) 中心 | GND(3) 中心 |
|------|----------------------|---------|------------|------------|
| 上左 | RC door switch L     | (1291.2, 766) | (1282.7, 766) | (1273.9, 766) |
| 下左 | RC door switch R     | (1291.2, 865) | (1282.7, 865) | (1273.9, 865) |
| 上右 | FC door switch up    | (1430.5, 766) | (1422.0, 766) | (1413.4, 766) |
| 下右 | FC door switch down  | (1430.5, 865) | (1422.0, 865) | (1413.4, 865) |

## X309 → sensor 完整连接（5 根线 + 3 根菊花链）

5 根 X309 直接出线（按 PDF path 终点 ↔ sensor pin 坐标匹配，误差 < 2 pt）：

| X309 pin | 标签 | path 终点 (pt) | 对端 pin (pt) | 对端 |
|----------|------|---------------|--------------|------|
| 2 | GND   | (1275.8, 765.9) | (1273.9, 766) | **RC door switch L** GND(3) |
| 3 | SIG 2 | (1292.7, 765.9) | (1291.2, 766) | **RC door switch L** out |
| 4 | SIG 3 | (1292.7, 865.1) | (1291.2, 865) | **RC door switch R** out |
| 5 | SIG 4 | (1432.0, 765.9) | (1430.5, 766) | **FC door switch up** out |
| 6 | SIG 5 | (1432.0, 865.1) | (1430.5, 865) | **FC door switch down** out |

3 根 sensor 间 GND 菊花链（独立 stroke path）：

| 起点 | 终点 | 含义 |
|------|------|------|
| (1284.2, 765.9) RC L GND(2) | (1275.8, 865.1) RC R GND(3) | RC L → RC R |
| (1284.2, 865.1) RC R GND(2) | (1415.1, 865.1) FC down GND(3) | RC R → FC down |
| (1423.5, 865.1) FC down GND(2) | (1415.1, 765.9) FC up GND(3) | FC down → FC up |

## 公共 GND 完整拓扑

```
X309 pin 2 (GND)
     │
     ▼
RC L GND(3) → [RC L 内部] → RC L GND(2)
                                  │
                                  ▼
                           RC R GND(3) → [RC R 内部] → RC R GND(2)
                                                            │
                                                            ▼
                                                    FC down GND(3) → [FC down 内部] → FC down GND(2)
                                                                                            │
                                                                                            ▼
                                                                                     FC up GND(3)
                                                                                     (链尾，GND(2) 未接)
```

## 信号汇总（最终）

| X309 pin | 信号 | 连接 sensor | sensor pin |
|----------|------|-------------|-----------|
| 2 | GND   | 4 个 sensor 公共 | GND（菊花链入口 = RC L GND(3)） |
| 3 | SIG 2 | RC door switch L    | out (pin 1) |
| 4 | SIG 3 | RC door switch R    | out (pin 1) |
| 5 | SIG 4 | FC door switch up   | out (pin 1) |
| 6 | SIG 5 | FC door switch down | out (pin 1) |

## 与之前栅格视觉结果对比

| 方法 | X309 非空 pin | SIG ↔ sensor 映射 | GND 菊花链顺序 |
|------|--------------|-------------------|---------------|
| 原 PNG 全图 (6600×5100) 目视 | 误判 7 个全非空 | 没做 | 没做 |
| `x309.png` 紧凑裁图 + 放大 4× | 修正为 5 个 ✓ | 追不到（线交叉太密） | 追不到 |
| 1_Ext. door sensor.png 视觉追线 | 5 个 ✓ | 4! 种可能，不敢猜 | 追不到 |
| **PDF 矢量层 (本文)**          | **5 个 ✓** | **4/4 全确定** | **全确定** |

**结论**：在有矢量 PDF 的前提下，wiring diagram 的 pin 接线解析应该走 PDF 矢量层而不是栅格视觉。
