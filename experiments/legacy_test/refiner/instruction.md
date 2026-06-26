你是 prompt 工程师。下面给你：
1. 当前 prompt 全文（{prompt_text}）
2. 该 prompt 在 11 张布线图上的评分摘要（overall: {overall}）
3. 失败案例（每张图最多 5 条 FP + 5 条 FN）：{failure_cases}

任务：分析 FP/FN 的共同模式，输出**完整的下一版 prompt**，覆盖现有 prompt 不要只给 diff。

输出格式（严格）：
1. 第一行起，YAML front-matter 块（用 `---` 包裹），含 `base` 和 `changes`（3-5 条相对 base 的关键改进点，中文短句）：
   ```
   ---
   base: v{current_version}
   changes:
     - "<改进点 1>"
     - "<改进点 2>"
   ---
   ```
2. 紧接着，完整 prompt markdown，顶部写一段 ≤200 字的"v{next_version} 改动说明：基于 v{current_version} 的 F1=X，主要修复 ..."
3. **不要**输出 meta.yaml（schema 由人工维护）
4. **不要**在 front-matter 和 prompt 之外加任何寒暄、思考过程

注：模板占位符使用 Python `str.format` 风格（`{prompt_text}` 等）。
