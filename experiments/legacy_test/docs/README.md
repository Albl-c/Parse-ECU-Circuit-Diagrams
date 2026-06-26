# DCU 接线图 L2 识别测试

## 项目结构

```
test/
├── config/        # 配置（API key、DPI、路径常量）
├── pdf_processor/ # PDF → PNG 转换
├── prompts/       # 版本化提示词（v1, v2, ...）
├── l2_tester/     # 调模型 + 解析校验
├── analysis/      # 汇总 + 可视化 + DSV 输出
├── result/        # 测试 JSON / DSV / MD 落盘
├── ground_truth/  # 预留：人工标注真值
├── evaluator/     # 预留：正确率评估
├── logs/          # 运行日志
└── main.py        # 一键入口
```

## 快速开始

```bash
source venv/bin/activate

# PDF → PNG（archived 19 张）
python pdf_processor/convert_archived.py

# 跑 L2 批量
python -m l2_tester.runner --prompt v1

# 跑单张
python -m l2_tester.runner --image pdf_processor/archived/<some>.png --prompt v1

# 分析
python main.py --stage analyze
```

详细设计见 `docs/superpowers/specs/`。
