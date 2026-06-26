# Prompt 精炼闭环 — 使用说明

> 一句话：用 `python -m loop` 把"跑模型 → 算分 → 看分 → 让 Claude 出新 prompt"四步串成一条命令链。

## 1. 系统全貌

```
        ┌──────────────────────────────────────────────────────────┐
        │  prompts/vN/{prompt.md, meta.yaml}   ← 当前 prompt + schema│
        │  ground_truth/truth_table/N.json     ← 真值（loader 产出）│
        │  pdf_processor/archived/N_*.png      ← 测试图              │
        └─────────────────────────────┬────────────────────────────┘
                                      │
                                      ▼
                           ┌──────────────────────┐
                           │  l2_tester (runner)  │ 跑 Qwen 视觉模型
                           └──────────┬───────────┘
                                      ▼
                         result/vN/{run_id}/raw.json
                                      │
                                      ▼
                           ┌──────────────────────┐
                           │  scorer (match)      │ canonical 映射 + F1 算分
                           └──────────┬───────────┘
                                      ▼
                         result/vN/{run_id}/eval.json
                                      │
                       ┌──────────────┴──────────────┐
                       ▼                             ▼
              ┌────────────────┐          ┌────────────────────┐
              │  frontend      │          │  refiner (Claude)  │
              │  (Flask 浏览器)│          │  分析 → prompt 草稿│
              └────────────────┘          └─────────┬──────────┘
                                                    ▼
                                  refiner/drafts/v(N+1).prompt.md
                                  ↓（人工 review）
                                  prompts/v(N+1)/{prompt.md, meta.yaml}
```

## 2. 各部分作用

| 模块 | 路径 | 作用 |
|------|------|------|
| **prompts/** | `prompts/v1/prompt.md` + `meta.yaml` | 提示词文本 + 字段映射元数据。`meta.yaml.output_schema` 告诉 scorer "模型 raw 字段 → canonical 列名"，`normalize` 控制比对松紧度 |
| **ground_truth/** | `source.xlsx` + `loader.py` + `truth_table/{N}.json` | Excel 11 sheet 转成 11 份 canonical JSON。每张图一份，列固定 `ECU_Type / Interface / Device_Type / Connector / Index` |
| **pdf_processor/archived/** | `N_*.pdf` + `N_*.png` | 11 张测试图（PDF + PNG 同名共存）。N 前缀 = sheet ID |
| **l2_tester/** | `runner.py` `analyzer.py` `api_client.py` | 调 Qwen 视觉 API 跑推理，每张图约 30-300 秒（图越复杂越慢） |
| **scorer/** | `match.py` `score.py` | 行级 exact-match + F1 评分。读 `output_schema` 把模型字段重命名到 canonical，按 `normalize` 规范化后比对 GT |
| **frontend/** | `app.py` + 模板 | 本地 Flask，浏览器看每张图的 predicted vs gt 对比，TP 绿 / FP 红 / FN 灰 |
| **refiner/** | `refine.py` + `instruction.md` | Claude API 客户端。读当前 prompt + eval.json 中的失败案例 → 产出下一版 prompt **草稿**（不自动覆盖，需人工 review 落地） |
| **loop/** | `__main__.py` `run.py` `paths.py` | 统一 CLI 编排，把上面 6 个模块串成 6 个子命令 |
| **result/** | `result/v1/{run_id}/{raw,eval,runner.log}` | 每次跑的产物。`run_id` = `YYYYMMDD_HHMMSS` |

## 3. 环境准备

```bash
cd /home/chenxinyu/cl/test
source venv/bin/activate
pip install -r requirements.txt
```

API key 放 `config/.env`（项目已用 `python-dotenv` 加载，refiner 会自动读到）：

```bash
# 复制模板（首次）
cp config/.env.example config/.env
# 编辑 config/.env，至少填这两行：
#   QWEN_API_KEY=<你的 Qwen key>
#   ANTHROPIC_API_KEY=sk-ant-...
```

> `config/.env` 已在 `.gitignore` 里，不会被提交。临时调试也可以 `export ANTHROPIC_API_KEY=...`，二者都能识别，环境变量优先。

## 4. CLI 子命令速查

```bash
python -m loop gt-build                              # xlsx → truth_table/N.json（GT 变更时重跑）
python -m loop run    --prompt v1 [--only 1,3,5]     # 跑推理，产 raw.json
python -m loop score  --prompt v1 [--run TS]         # 算分，产 eval.json
python -m loop round  --prompt v1 [--only 1,3,5]     # run + score 一气呵成 ★最常用
python -m loop serve  [--port 5500]                  # 起前端浏览器（默认 5500，避开 5000 常见冲突）
python -m loop refine --prompt v1 [--run TS] [--model sonnet|opus]
                                                     # Claude 出新版 prompt 草稿
```

约定：
- `--prompt` 不传 → 取 `prompts/` 字典序最大版本（当前 v1/v2 → 默认 v2）
- `--run` 不传 → 取该版本最新 run
- `--only` 跑子集，逗号分隔 sheet ID（11 张全跑约 50 分钟，调试用 `--only 1` 或 `--only 1,3,5`）
- 所有命令幂等：重跑同 run_id 会覆盖 `eval.json`，不动 `raw.json`

## 5. 跑一次完整测试

```bash
# 1. 真值就绪（已完成，11 份 JSON 在 ground_truth/truth_table/）
python -m loop gt-build         # 重新生成（如改了 source.xlsx）

# 2. 单图调试（约 1 分钟，验证链路通）
python -m loop round --prompt v1 --only 1

# 3. 看结果
python -m loop serve            # 浏览器开 http://localhost:5500
                                # 左侧选 v1 → 最新 run，右侧看每张图 diff
                                # 端口冲突可加 --port 8080 等

# 4. 全量跑（约 50 分钟）
python -m loop round --prompt v1
```

输出落在 `result/v1/<run_id>/`：
- `raw.json` —— 模型原始输出
- `eval.json` —— 评分结果（含 overall F1 + 每图 diff 详情）
- `runner.log` —— stdout 副本

## 6. 优化 prompt 的迭代闭环

```
┌─────────────────────────────────────────────────────────────┐
│  loop round --prompt vN     ← 跑一轮基线                    │
│         │                                                   │
│         ▼                                                   │
│  loop serve                 ← 浏览器看哪些行 FP/FN          │
│         │                                                   │
│         ▼                                                   │
│  loop refine --prompt vN    ← Claude 读 eval.json 出草稿    │
│         │                                                   │
│         ▼                                                   │
│  refiner/drafts/v(N+1).prompt.md                            │
│         │                                                   │
│         ▼                                                   │
│  人工 review → 写 prompts/v(N+1)/                           │
│    • cp refiner/drafts/v(N+1).prompt.md prompts/v(N+1)/prompt.md
│    • 新建 prompts/v(N+1)/meta.yaml（拷 vN 的 meta，调字段映射） │
│         │                                                   │
│         ▼                                                   │
│  loop round --prompt v(N+1) ← 跑新版                        │
│         │                                                   │
│         ▼                                                   │
│  loop serve                 ← 前端并列对比 vN / v(N+1) 的 F1│
│         │                                                   │
│         └────► F1 改善则保留，否则回退（删 prompts/v(N+1)/）│
└─────────────────────────────────────────────────────────────┘
```

### 6.1 关键文件：`prompts/vN/meta.yaml`

scorer 唯一感知 prompt 差异的地方。新版 prompt 改字段名只要改这个文件：

```yaml
output_schema:
  # 模型 raw 字段名 → canonical 列名
  ecu_type: ECU_Type
  interface: Interface
  device_type: Device_Type          # v1 是 connected_device
  connector: Connector
  index: Index

normalize:
  trim: true               # 两端空白
  collapse_ws: true        # 多空白合一
  strip_parens: true       # 丢弃 () 内附注（"Light(12V)" → "Light"）
  case_insensitive: true   # 大小写不敏感
```

调 `normalize` 是降低 FN 的快捷办法（不改 prompt 也能提高 F1，但有"作弊"嫌疑——优先让 prompt 自己更准）。

### 6.2 refiner 工作机制

`loop refine --prompt v1` 做的事：

1. `prompts.loader.load_prompt("v1")` 取当前 prompt 全文
2. 找最新（或 `--run` 指定的）`result/v1/{ts}/eval.json`
3. 从中挑每张图 ≤5 条 FP + ≤5 条 FN，组织成失败案例文本
4. 喂给 Claude（默认 `claude-sonnet-4-6`，`--model opus` 切 `claude-opus-4-7`）
5. 写 `refiner/drafts/v2.prompt.md`

**refiner 不会**：
- 自动覆盖 `prompts/vN/prompt.md`
- 写 `meta.yaml`（字段映射由人工把关，避免 LLM 改字段名静默失配）
- 落地新版本（需要你手动 `cp` + 创建 `meta.yaml`）

### 6.3 落地新 prompt 的人工步骤

```bash
# 假设 refine 产出了 v3 草稿
cat refiner/drafts/v3.prompt.md   # 先读一遍

mkdir -p prompts/v3
cp refiner/drafts/v3.prompt.md prompts/v3/prompt.md

# 写 meta.yaml（拷 v2 的改）
cp prompts/v2/meta.yaml prompts/v3/meta.yaml
# 编辑：把 name 改成 v3、base: v2、changes 写下做了啥
# 如果 v3 改了字段名，对应改 output_schema

# 跑新版
python -m loop round --prompt v3
python -m loop serve   # 浏览器对比 v1 / v2 / v3 的 overall F1
```

## 7. 调试常见问题

| 现象 | 原因 / 排查 |
|------|-------------|
| `loop run` 报 `prompt 版本不存在` | `prompts/<v>/prompt.md` 文件缺失 |
| `loop score` 报 `meta 文件不存在` 或 `KeyError: 'output_schema'` | 新建的 prompt 版本忘了写 `meta.yaml` 或漏了 `output_schema` 块 |
| `loop score` F1 = 0 但模型明显跑对了 | `output_schema` 字段名映射写错（模型输出字段 ≠ meta 里左侧名字）；用 `cat result/vN/ts/raw.json \| jq '.[0].parsed_data.interfaces[0]'` 看实际字段 |
| `loop serve` 打开页面空白 | F12 看控制台；多半是 `result/` 下没数据，先跑 `loop round` |
| 浏览器进 `localhost:5xxx` 看到陌生登录页 | 端口被别的本地服务占了（如同机有人在跑 web app）。先 `curl -s localhost:5500/` 看 title 是不是 "Prompt 精炼闭环"，不是就 `loop serve --port 8080` 换 |
| `loop refine` 报 `ANTHROPIC_API_KEY` 缺失 | 在 `config/.env` 里加 `ANTHROPIC_API_KEY=sk-ant-...`（或临时 `export`） |
| 跑 11 张图太慢 | `--only 1,3,5` 先调小数据集；推理慢是 Qwen 服务延迟问题，本地无法加速 |
| GT 改了但分数没变 | GT 不会自动重 build，需 `python -m loop gt-build` |

## 8. 测试

```bash
source venv/bin/activate
python -m pytest tests/ -v   # 50 个单测，<1 秒跑完
```

- `tests/test_ground_truth_loader.py` — xlsx → JSON
- `tests/test_match.py` — normalize + 行匹配
- `tests/test_score.py` — scorer 集成
- `tests/test_frontend.py` — Flask 路由
- `tests/test_refine.py` — refiner（Claude API 全部 mock，不烧 token）
- `tests/test_loop.py` — CLI 派发

不含的测试：真实跑 `loop run`（要烧 Qwen 调用、约 50 分钟），真实跑 `loop refine`（要烧 Claude token）。这两个是手工 smoke 验收。

## 9. 不要做的事

- **不要**手改 `result/vN/{ts}/*.json`（破坏可追溯性）
- **不要**直接覆盖 `prompts/vN/prompt.md`，每次精炼建一个新 `vN+1`（保留历史可回退）
- **不要**让 refiner 写 `meta.yaml`（schema 由人工把关）
- **不要**动 `result/time_0/` `time3/` `time4/`（历史快照，新链路不读不写）
- **不要**在生产之外跑 `--debug`（Flask 自动 reload 可能在跑分时炸）

## 10. 文件清单

| 路径 | 状态 |
|------|------|
| `loop/{__main__,run,paths}.py` | 新增（CLI 编排） |
| `ground_truth/{loader,__main__}.py` | 新增（xlsx → JSON） |
| `ground_truth/truth_table/{1..11}.json` | 新增（真值，gt-build 产出） |
| `scorer/{match,score,__main__}.py` | 新增（评分） |
| `frontend/{app,templates,static,fixtures}` | 新增（Flask） |
| `refiner/{refine,__main__,instruction.md,README.md}` | 新增（Claude refiner） |
| `prompts/v1/meta.yaml` | 改（加 `output_schema` + `normalize`） |
| `prompts/v2/meta.yaml` | **待补**：缺 `output_schema` + `normalize`，scorer 跑 v2 会炸 |
| `l2_tester/`、`pdf_processor/converter.py`、`prompts/loader.py` | 不动 |
| `docs/superpowers/specs/2026-05-22-prompt-refinement-loop-design.md` | 设计 spec |
