# refiner/

读 eval.json + 当前 prompt → Claude API → 写 drafts/v{N+1}.prompt.md（人工 review 后落地为 prompts/v{N+1}/）

## 用法

API key 配置（任选其一，环境变量优先）：

```bash
# 推荐：写入 config/.env
echo 'ANTHROPIC_API_KEY=sk-ant-...' >> config/.env

# 或临时 export
export ANTHROPIC_API_KEY=sk-ant-...
```

跑：

```bash
python -m refiner --prompt v1 [--run 20260522_xxx] [--model sonnet|opus]
```

## 模型映射

- `sonnet` → `claude-sonnet-4-6`（默认）
- `opus`   → `claude-opus-4-7`
