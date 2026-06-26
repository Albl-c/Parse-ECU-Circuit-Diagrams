# evaluator/

预留目录，本期不实现。

未来用途：对比 `l2_tester` 输出的 `parsed_data.interfaces` 与 `ground_truth/<stem>.json`，计算 precision/recall/F1。

与 `analysis/` 的边界：
- `analysis/` 看"格式合法率"（JSON 解析 / 字段齐全率）
- `evaluator/` 看"内容正确率"（值是否匹配真值）
