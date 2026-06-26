# 裁剪图片测试链路：支持 Qwen ↔ Claude 后端切换

## 背景

`test/pdf_processor/cropped_image/test_recognize.py` 是裁剪图片识别效果的 ad-hoc 测试入口。当前实现把 `QwenVisionAPI()` 写死在 `run_one()` 里（test_recognize.py:58），sidecar JSON 字段 `model` 也硬编码读 `settings.QWEN_MODEL`（test_recognize.py:90），无法在不改源码的前提下用 Claude 跑同一批裁块做横向对比。

同文件 `test/l2_tester/api_client.py` 已经定义了与 `QwenVisionAPI` 方法签名兼容的 `ClaudeAPI` 类（api_client.py:424），返回的 response 结构也已经对齐到 OpenAI 风格，`L2Analyzer` 零改动就能接受任意一个。所以这次改动的本质是把 client 实例化做成可参数化、并让 sidecar 落档路径区分后端。

## 目标

- `test_recognize.py` 通过 CLI 参数选择 backend（qwen / claude）以及 backend 内具体模型 id
- 默认行为保持向后兼容：不传 `--backend` 时仍然走 Qwen
- 两个后端的 sidecar 不互相覆盖，可同时保留同一张图在两个模型下的结果用于对比
- 不引入新的 client 类，复用 `api_client.py` 已有的 `QwenVisionAPI` 和 `ClaudeAPI`

## 非目标

- 不修改 `l2_tester/analyzer.py`、`l2_tester/api_client.py`、`config/settings.py`
- 不修改前端 `/crops` 页面读取路径（独立任务，等脚本验证后再处理）
- 不引入 litellm/openai 这类统一网关 SDK
- 不调整图像优化策略（Qwen 端默认压 2048px JPEG、Claude 端原图 base64 的差异保留，后续如有需要再加 `--no-optimize`）
- 不动 `crop.py`、`mask.py`

## 设计

### CLI 接口

`test_recognize.py` 在现有 argparse 上新增两个参数：

| 参数 | 取值 | 默认 | 说明 |
|---|---|---|---|
| `--backend` | `qwen` \| `claude` | `qwen` | 选择调用哪个 API 客户端 |
| `--model`   | 任意字符串       | `None` | 透传给 client 构造函数；不传则各自走 `settings.QWEN_MODEL` / `settings.CLAUDE_MODEL` |

示例：

```bash
# 默认 Qwen（与现有用法等价）
python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png

# 切换 Claude，模型用 settings.CLAUDE_MODEL（默认 claude-opus-4-7）
python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --backend claude

# 显式指定模型 id
python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --backend claude --model claude-opus-4-7
python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --backend qwen   --model qwen-vl-max

# 与其他参数自由组合
python pdf_processor/cropped_image/test_recognize.py --backend claude --prompt v10 --masked
python pdf_processor/cropped_image/test_recognize.py --backend claude              # 批量跑 image/ 下全部 png
```

其他既有参数（位置参数 `image`、`--prompt`、`--masked`）行为不变。

### Client 工厂

在 test_recognize.py 内新增一个本地函数（不放到 api_client.py，因为只此一处使用）：

```python
def build_client(backend: str, model: str | None):
    if backend == "qwen":
        return QwenVisionAPI(model=model)
    if backend == "claude":
        return ClaudeAPI(model=model)
    raise ValueError(f"未知 backend: {backend!r}（支持: qwen, claude）")
```

`QwenVisionAPI.__init__` 和 `ClaudeAPI.__init__` 都已经支持可选 `model=` 参数，传 `None` 时各自回落到 `settings.*_MODEL`。

### 输出目录分桶

sidecar 落档路径由 `cropped_image/output/<图名>.result.json` 改为 `cropped_image/output/<backend>/<图名>.result.json`：

```
cropped_image/output/
  ├─ qwen/
  │   └─ 1_Illumination.result.json
  └─ claude/
      └─ 1_Illumination.result.json
```

实现：把 `OUTPUT_DIR` 从模块级常量改为在 `run_one()` 内按 backend 计算：`out_dir = HERE / "output" / backend`，写入前 `mkdir(parents=True, exist_ok=True)`。

### sidecar payload 字段

现状（test_recognize.py:87-106）：

```python
"model": getattr(settings, "QWEN_MODEL", None),
```

改为：

```python
"backend": backend,
"model":   client.model,
```

`client.model` 在 `QwenVisionAPI` 和 `ClaudeAPI` 两边都是实例属性，能反映本次实际使用的模型 id（而非 settings 默认值）。其余字段（`image`、`prompt_version`、`ran_at`、`elapsed_seconds`、`api_success`、`json_valid`、`structure_valid`、`overall_success`、`api_error`、`validation_error`、`parsed_data`、`raw_response`、`reasoning`、`image_source`、`mask_spec`）保持不变。

### 函数签名调整

`run_one(img_path, version, prompt_text, masked=False)` 改为 `run_one(img_path, version, prompt_text, client, backend, masked=False)`：

- `client` 由 `main()` 在循环外构造一次，避免每张图都重新初始化
- `backend` 用于决定 sidecar 子目录和 payload 字段
- 打印行加一段 `backend=...` 让日志一眼能看出本次跑的是哪个模型

`main()` 的对应改动：

```python
client = build_client(args.backend, args.model)
print(f"使用 prompt 版本: {version}  backend={args.backend}  model={client.model}  "
      f"source={'masked' if args.masked else 'raw'}")
...
for p in targets:
    if not p.exists():
        print(f"[跳过] {p} 不存在")
        continue
    run_one(p, version, prompt_text, client, args.backend, masked=args.masked)
```

## 验证

- `python pdf_processor/cropped_image/test_recognize.py --help` 能看到新的 `--backend` 和 `--model` 参数
- 不带 `--backend` 跑一张图：结果落 `output/qwen/<图名>.result.json`，sidecar 内 `"backend": "qwen"`、`"model"` 为实际模型
- 带 `--backend claude` 跑同一张图：结果落 `output/claude/<图名>.result.json`，两个文件互不覆盖
- 带 `--backend claude --model claude-opus-4-7` 跑：sidecar 内 `"model": "claude-opus-4-7"`
- 错误 backend（如 `--backend gpt`）应在启动时 `ValueError` 退出，不发起任何 API 请求

## 改动清单

仅 `test/pdf_processor/cropped_image/test_recognize.py` 一个文件：

- 新增 `from l2_tester.api_client import ClaudeAPI`（与现有 `QwenVisionAPI` import 同行）
- 新增 `build_client()` 函数（模块级）
- 删除模块级 `OUTPUT_DIR = HERE / "output"`（改到 `run_one` 内部按 backend 算）
- `run_one()` 签名加 `client, backend` 形参，删除内部 `client = QwenVisionAPI()`，更新 sidecar 路径和 payload 字段
- `main()` 内 argparse 加 `--backend`、`--model` 参数，调用前构造 client 并传给 `run_one`
- 顶部 docstring 用法示例补一行 `--backend` 演示

预计净增 ~20 行，无新文件。

## 风险与回退

- **风险 1**：前端 `/crops` 页面如果硬编码 `cropped_image/output/*.result.json` glob，分目录后会读不到。
  - **缓解**：本设计文档明确"不动前端"，需在合并/部署前与前端使用者沟通；如急用可临时保留 `--flat-output` 开关跳过分桶（本次不做，YAGNI）。
- **风险 2**：`ClaudeAPI` 默认走 anthropic SDK，依赖环境变量 `ANTHROPIC_API_KEY`（项目记忆显示已配置 litellm 代理）。若 `.env` 未配置会在第一次调用时 `ValueError`。
  - **缓解**：错误信息已经在 `ClaudeAPI.__init__` 抛出（api_client.py:462），用户能立刻定位。
- **风险 3**：两个后端的图像优化策略不一致（Qwen resize+JPEG、Claude 原图 base64），横向对比时质量基线不同。
  - **缓解**：本次记录在"非目标"，后续单独加 `--no-optimize` 时再统一。
- **回退**：所有改动集中在一个文件，`git checkout -- test/pdf_processor/cropped_image/test_recognize.py` 即可还原（注意：`cl` 当前不是 git 仓库，需另行做物理备份或依赖编辑器历史）。
