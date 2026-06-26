# 裁剪图片测试链路：Qwen ↔ Claude 后端切换 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让 `test/pdf_processor/cropped_image/test_recognize.py` 支持 CLI `--backend qwen|claude` 与 `--model <id>`，sidecar 按 backend 分桶到 `output/<backend>/`，payload 写入 `backend` 与实际 `model`，默认行为对老用法零破坏。

**Architecture:** 单文件改动 + 一个本地工厂函数 `build_client(backend, model)`，复用 `l2_tester/api_client.py` 既有的 `QwenVisionAPI` / `ClaudeAPI`（两者已对齐 OpenAI 风格响应，`L2Analyzer` 零改动接入）。

**Tech Stack:** Python 3, argparse, pytest, monkeypatch（注入假 key 绕过 `__init__` 的 key 校验）。无新增依赖。

**Spec:** `/home/chenxinyu/cl/docs/superpowers/specs/2026-06-02-cropped-image-backend-switch-design.md`（已批准，不可改）。

**环境备注：** `cl` 目录不是 git 仓库；所有"commit"概念替换为"保存检查点 / 看一眼 diff"。venv 入口：`cd /home/chenxinyu/cl/test && source venv/bin/activate`。

---

## File Structure

### Modify

| 文件 | 职责 |
|---|---|
| `/home/chenxinyu/cl/test/pdf_processor/cropped_image/test_recognize.py` | 加 `--backend` `--model` 两个 argparse 参数；新增模块级 `build_client(backend, model)` 工厂；`run_one` 签名加 `client, backend`；sidecar 路径改为 `output/<backend>/<图名>.result.json`；payload 字段 `model` 改为 `client.model`，新增 `backend`；顶部 docstring 加 backend 用法示例 |

### Create

| 文件 | 职责 |
|---|---|
| `/home/chenxinyu/cl/test/tests/test_recognize_cli.py` | pytest 单测覆盖 `build_client()` 与 argparse 解析；不调真实 API；用 `monkeypatch.setenv` 注入假 key 绕过 `__init__` 校验 |

### Read-only references

- `/home/chenxinyu/cl/test/l2_tester/api_client.py`（`QwenVisionAPI` line 27 / `ClaudeAPI` line 424；构造签名都接受可选 `model=`，缺省回落 `settings.*_MODEL`；`__init__` 内会校验 key 并 raise）
- `/home/chenxinyu/cl/test/config/settings.py`（默认 `QWEN_MODEL=qwen3.6-plus`、`CLAUDE_MODEL=claude-opus-4-7`；key 从 env 读取，默认空串）
- `/home/chenxinyu/cl/test/l2_tester/analyzer.py`（`L2Analyzer.__init__(api_client=...)` 接受任一 client；`test_image(image_path)` 内部只调 `client.analyze_image / extract_response_text`，两后端都已实现）

---

## Key Design Decisions（来自 spec，固化在此避免漂移）

1. **工厂函数返回真实 client 实例**（`QwenVisionAPI` 或 `ClaudeAPI`），不引入新基类、不引入 litellm 网关。
2. **`build_client` 单测如何处理 `__init__` 校验 key？** 采用 **方案 A**：用 `monkeypatch.setenv("QWEN_API_KEY", "test")` / `monkeypatch.setenv("ANTHROPIC_API_KEY", "test")`，让真实 `__init__` 跑通。为避免 `ClaudeAPI.__init__` 实际创建 `Anthropic(api_key=...)` 客户端依赖网络/SDK 状态，用 `monkeypatch.setattr("anthropic.Anthropic", lambda **kw: object())` 拦截。
3. **`--backend qwen`** 必须等价于不传，保证既有命令行无破坏。
4. **错误 backend** 在 `build_client` 内 `raise ValueError`，不发起 API 调用。

---

## Tasks

### Task 1: 读基线 + 跑现有 `--help` 记录当前行为

- [ ] 读完 `/home/chenxinyu/cl/test/pdf_processor/cropped_image/test_recognize.py` 全文（142 行），心里有数
- [ ] 跑一次 `cd /home/chenxinyu/cl/test && source venv/bin/activate && python pdf_processor/cropped_image/test_recognize.py --help`，记录当前 `--help` 输出，作为后续对照
- [ ] 跑一次 `pytest tests/ -q`，确认现有测试是绿的（如有红的，记录但不修，本计划不负责）
- [ ] 保存检查点 / 看一眼 diff（此步无文件改动）

---

### Task 2: 为 `build_client` 写失败测试（红）

- [ ] 创建 `/home/chenxinyu/cl/test/tests/test_recognize_cli.py`，写入下列内容：

```python
"""test_recognize.py 的 CLI 与 client 工厂单测。

不调真实 API：
- 用 monkeypatch.setenv 注入假 key 绕过 QwenVisionAPI / ClaudeAPI 的 __init__ 校验
- 用 monkeypatch.setattr 拦截 anthropic.Anthropic 构造，避免依赖真实 SDK 状态
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

# 让 import 找到 test/ 下的包（与 test_recognize.py 顶部一致）
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from pdf_processor.cropped_image import test_recognize as TR  # noqa: E402
from l2_tester.api_client import QwenVisionAPI, ClaudeAPI       # noqa: E402


@pytest.fixture
def fake_keys(monkeypatch):
    """注入假 API key + 拦截 anthropic.Anthropic 构造，让 __init__ 能跑通。"""
    monkeypatch.setenv("QWEN_API_KEY", "fake-qwen-key")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-anthropic-key")
    # settings 模块在 import 时已经读过 env，这里直接打补丁
    from config import settings
    monkeypatch.setattr(settings, "QWEN_API_KEY", "fake-qwen-key", raising=False)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "fake-anthropic-key", raising=False)
    # 拦截 Anthropic SDK 构造，避免触网
    import anthropic
    monkeypatch.setattr(anthropic, "Anthropic", lambda **kw: object())


# ----- build_client -----

def test_build_client_qwen_returns_qwen_instance(fake_keys):
    client = TR.build_client("qwen", None)
    assert isinstance(client, QwenVisionAPI)


def test_build_client_claude_returns_claude_instance(fake_keys):
    client = TR.build_client("claude", None)
    assert isinstance(client, ClaudeAPI)


def test_build_client_qwen_passes_model(fake_keys):
    client = TR.build_client("qwen", "qwen-vl-max")
    assert client.model == "qwen-vl-max"


def test_build_client_claude_passes_model(fake_keys):
    client = TR.build_client("claude", "claude-opus-4-7")
    assert client.model == "claude-opus-4-7"


def test_build_client_qwen_default_model_from_settings(fake_keys):
    from config import settings
    client = TR.build_client("qwen", None)
    assert client.model == settings.QWEN_MODEL


def test_build_client_claude_default_model_from_settings(fake_keys):
    from config import settings
    client = TR.build_client("claude", None)
    assert client.model == settings.CLAUDE_MODEL


def test_build_client_unknown_backend_raises(fake_keys):
    with pytest.raises(ValueError, match="未知 backend"):
        TR.build_client("gpt", None)
```

- [ ] 跑 `pytest tests/test_recognize_cli.py -q`，确认全红（`AttributeError: module 'test_recognize' has no attribute 'build_client'` 之类）
- [ ] 保存检查点

---

### Task 3: 实现 `build_client`（绿）

- [ ] 编辑 `/home/chenxinyu/cl/test/pdf_processor/cropped_image/test_recognize.py`：
  - 改 import 行
    - 原：`from l2_tester.api_client import QwenVisionAPI          # noqa: E402`
    - 新：`from l2_tester.api_client import QwenVisionAPI, ClaudeAPI   # noqa: E402`
  - 在 `latest_prompt_version()` 函数之前（约 line 47 上方），新增：

```python
def build_client(backend: str, model: str | None):
    """按 backend 实例化 client；model=None 时各自走 settings 默认值。"""
    if backend == "qwen":
        return QwenVisionAPI(model=model)
    if backend == "claude":
        return ClaudeAPI(model=model)
    raise ValueError(f"未知 backend: {backend!r}（支持: qwen, claude）")
```

- [ ] 跑 `pytest tests/test_recognize_cli.py -q`，确认 7 个 build_client 用例全绿
- [ ] 保存检查点

---

### Task 4: 为 argparse `--backend` `--model` 写测试（红）

- [ ] 在 `/home/chenxinyu/cl/test/tests/test_recognize_cli.py` 末尾追加：

```python
# ----- argparse -----
# test_recognize.main() 内部构造 parser；为可测试性，我们改 main() 把 parser 构造抽到
# 模块级 _build_parser()，main() 只调一次 parse_args()。下方测试针对 _build_parser()。

def test_parser_defaults():
    parser = TR._build_parser()
    args = parser.parse_args([])
    assert args.image is None
    assert args.prompt is None
    assert args.masked is False
    assert args.backend == "qwen"
    assert args.model is None


def test_parser_backend_claude():
    parser = TR._build_parser()
    args = parser.parse_args(["--backend", "claude"])
    assert args.backend == "claude"


def test_parser_backend_choices_reject_invalid():
    parser = TR._build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--backend", "gpt"])


def test_parser_model_passthrough():
    parser = TR._build_parser()
    args = parser.parse_args(["--backend", "claude", "--model", "claude-opus-4-7"])
    assert args.model == "claude-opus-4-7"


def test_parser_positional_image_still_works():
    parser = TR._build_parser()
    args = parser.parse_args(["1_Illumination.png", "--backend", "qwen"])
    assert args.image == "1_Illumination.png"
    assert args.backend == "qwen"


def test_parser_combines_with_existing_flags():
    parser = TR._build_parser()
    args = parser.parse_args(["--backend", "claude", "--prompt", "v10", "--masked"])
    assert args.backend == "claude"
    assert args.prompt == "v10"
    assert args.masked is True
```

- [ ] 跑 `pytest tests/test_recognize_cli.py -q`，确认 6 个新测试全红（`AttributeError: module ... has no attribute '_build_parser'`）
- [ ] 保存检查点

---

### Task 5: 抽 `_build_parser()` + 加 `--backend` `--model`（绿）

- [ ] 编辑 `/home/chenxinyu/cl/test/pdf_processor/cropped_image/test_recognize.py`，把 `main()` 内的 argparse 构造抽成模块级函数。在 `main()` 之前插入：

```python
def _build_parser() -> argparse.ArgumentParser:
    """模块级 parser 构造（便于单测）。"""
    ap = argparse.ArgumentParser()
    ap.add_argument("image", nargs="?", help="本目录下的 png 文件名；不传则跑本目录所有 *.png")
    ap.add_argument("--prompt", default=None, help="prompts/vN 版本号；默认用最新版")
    ap.add_argument("--masked", action="store_true",
                    help="从 image_masked/ 读图（mask.py 的产物），不加默认读 image/")
    ap.add_argument("--backend", choices=["qwen", "claude"], default="qwen",
                    help="选择调用哪个 API 客户端（默认 qwen，保持向后兼容）")
    ap.add_argument("--model", default=None,
                    help="透传给 client 的模型 id；不传则用 settings.QWEN_MODEL / CLAUDE_MODEL")
    return ap
```

- [ ] 把 `main()` 顶部三行（`ap = argparse.ArgumentParser()` 到 `args = ap.parse_args()`）替换为：

```python
    args = _build_parser().parse_args()
```

- [ ] 跑 `pytest tests/test_recognize_cli.py -q`，确认 13 个用例全绿
- [ ] 跑一次 `python pdf_processor/cropped_image/test_recognize.py --help`，肉眼确认 `--backend` `--model` 出现在 help 里
- [ ] 保存检查点

---

### Task 6: 改 `run_one` 签名 + 输出分桶 + sidecar 字段

> 这步无新增单测（涉及真实 client 实例化与 IO，单测价值低），靠 Task 7 手动 smoke test 验收。

- [ ] 编辑 `/home/chenxinyu/cl/test/pdf_processor/cropped_image/test_recognize.py`：

  **6.1** 删除模块级常量行（约 line 35）：
  ```python
  OUTPUT_DIR = HERE / "output"          # 识别结果 sidecar (.result.json) 落这里
  ```
  改为（保留注释）：
  ```python
  # OUTPUT_DIR 改为 run_one 内按 backend 算：HERE / "output" / backend
  ```

  **6.2** 改 `run_one` 签名（约 line 55）：
  ```python
  def run_one(img_path: Path, version: str, prompt_text: str,
              client, backend: str, masked: bool = False) -> None:
  ```

  **6.3** 删除 `run_one` 内的 client 构造行（约 line 58）：
  ```python
  client = QwenVisionAPI()
  ```
  （直接删，client 由参数传入）

  **6.4** 把 `run_one` 顶部打印行（约 line 57）改为带 backend 标识：
  ```python
      src_tag = "masked" if masked else "raw"
      print(f"\n=== {img_path.name}  (prompt={version}, source={src_tag}, "
            f"backend={backend}, model={client.model}) ===")
  ```

  **6.5** 改 sidecar 路径与写入（替换原 line 83-85 的三行）：
  ```python
      # 落 sidecar JSON 到 output/<backend>/，供前端 /crops 页面读
      out_dir = HERE / "output" / backend
      out_dir.mkdir(parents=True, exist_ok=True)
      sidecar = out_dir / (img_path.stem + ".result.json")
  ```

  **6.6** 改 payload 字段（替换原 line 87-90 的几行）：原 `payload = {` 块前两个字段改为：
  ```python
      payload = {
          "image": img_path.name,
          "prompt_version": version,
          "backend": backend,
          "model": client.model,
          "ran_at": datetime.now().isoformat(timespec="seconds"),
          ...  # 其余字段不变
  ```
  （`...` 占位仅示意，实际保留 spec 列出的全部既有字段）

  **6.7** 改 `main()` 内的循环（替换 line 119-121 的 print 行与 line 134-138 的循环）：
  ```python
      version = args.prompt or latest_prompt_version()
      client = build_client(args.backend, args.model)
      print(f"使用 prompt 版本: {version}  backend={args.backend}  "
            f"model={client.model}  source={'masked' if args.masked else 'raw'}")
      prompt_text = load_prompt(version)
      ...
      for p in targets:
          if not p.exists():
              print(f"[跳过] {p} 不存在")
              continue
          run_one(p, version, prompt_text, client, args.backend, masked=args.masked)
  ```

- [ ] 跑 `pytest tests/test_recognize_cli.py -q`，确认仍全绿（这步只该影响运行时行为，不影响 parser/build_client 测试）
- [ ] 跑全量 `pytest tests/ -q`，确认无回归
- [ ] 保存检查点

---

### Task 7: 更新顶部 docstring 用法示例

- [ ] 编辑 `/home/chenxinyu/cl/test/pdf_processor/cropped_image/test_recognize.py` 顶部 docstring（line 1-13），在用法示例段追加 `--backend` 示范。把 docstring 整段替换为：

```python
"""对裁剪后的图片跑一次识别，看模型输出。

用法（需要在 venv 里跑）：
    cd /home/chenxinyu/cl/test
    source venv/bin/activate
    python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png
    python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --prompt v9

    # 切换后端（默认 qwen，等价于不传 --backend）
    python pdf_processor/cropped_image/test_recognize.py 1_Illumination.png --backend claude
    python pdf_processor/cropped_image/test_recognize.py --backend claude --model claude-opus-4-7

不传 --prompt 默认用最新版本（按 vN 中 N 的数值最大）。
图名是 image/ 下的 png 文件名（crop.py 跑完落在 image/）。
不传图名则跑 image/ 下所有 *.png。
结果 sidecar (.result.json) 落到 output/<backend>/，两个后端互不覆盖。
"""
```

- [ ] 跑 `python pdf_processor/cropped_image/test_recognize.py --help`，肉眼确认 help 提示文字正确
- [ ] 保存检查点

---

### Task 8: 手动 smoke test（验收）

> 这一步真实调 API，无法在 CI 自动化；执行人按下列步骤操作并把结果贴回。

- [ ] 在 venv 里准备一张存在的图，例如确认 `test/pdf_processor/cropped_image/image/` 下任意一个 `.png`。如果目录空，先跑 `python pdf_processor/cropped_image/crop.py <某 pdf>` 生成；或临时拷贝任意 png 进去。记下文件名为 `<NAME>.png`
- [ ] 跑 Qwen 路径：
  ```bash
  cd /home/chenxinyu/cl/test && source venv/bin/activate
  python pdf_processor/cropped_image/test_recognize.py <NAME>.png
  ```
  验收：
  - 控制台打印行包含 `backend=qwen` 和 `model=<具体 qwen 模型 id>`
  - 文件存在：`test/pdf_processor/cropped_image/output/qwen/<NAME>.result.json`
  - sidecar 内 `"backend": "qwen"` 且 `"model"` 值与控制台一致

- [ ] 跑 Claude 路径（前提：`ANTHROPIC_API_KEY` 已通过 litellm 代理配置好）：
  ```bash
  python pdf_processor/cropped_image/test_recognize.py <NAME>.png --backend claude
  ```
  验收：
  - 文件存在：`test/pdf_processor/cropped_image/output/claude/<NAME>.result.json`
  - sidecar 内 `"backend": "claude"`、`"model": "claude-opus-4-7"`（或 settings 里实际配的）
  - 上一步的 `output/qwen/<NAME>.result.json` 未被覆盖（mtime 不变）

- [ ] 跑显式 model：
  ```bash
  python pdf_processor/cropped_image/test_recognize.py <NAME>.png --backend claude --model claude-opus-4-7
  ```
  验收：sidecar 内 `"model": "claude-opus-4-7"`

- [ ] 跑错误 backend：
  ```bash
  python pdf_processor/cropped_image/test_recognize.py <NAME>.png --backend gpt
  ```
  验收：argparse 直接拒（`error: argument --backend: invalid choice: 'gpt'`），不发起 API 请求

- [ ] **Fallback**：如果环境中 `ANTHROPIC_API_KEY` 未配置（`ClaudeAPI.__init__` 会 `raise ValueError("ANTHROPIC_API_KEY 未配置...")`），跳过 Claude 两步，只验证 Qwen 与"错误 backend"两步，并在最终汇报里明确"Claude smoke 已跳过，待 key 配置后补做"

---

## Self-Review（写完后已做一遍，下面是核对结论）

| 自查项 | 结论 |
|---|---|
| Spec Goal "CLI 选 backend / 选 model" | Task 4-5 覆盖（argparse + 单测）|
| Spec Goal "默认走 Qwen 向后兼容" | argparse `default="qwen"`；`test_parser_defaults` 断言 |
| Spec Goal "两 backend sidecar 不覆盖" | Task 6.5 分桶；Task 8 smoke 第 3 步验证 |
| Spec Goal "不引入新 client 类" | 工厂函数只 import 既有的两个类 |
| Spec 非目标 "不动 analyzer/api_client/settings" | 本计划只 modify 1 个源文件 + create 1 个测试文件 |
| Spec 非目标 "不引入 litellm/openai SDK" | 无新依赖 |
| `client.model` 字段存在性 | `QwenVisionAPI.__init__` line 48 + `ClaudeAPI.__init__` line 459 都赋了 `self.model`，正确 |
| `__init__` key 校验在单测的处理 | 选了方案 A（`monkeypatch.setenv` + `setattr(settings, ...)` + 拦截 `anthropic.Anthropic`），代码已贴全 |
| 占位符 / TBD / "类似上面" | 零，全部贴出可粘贴代码（Task 6 的几处 inline 改动用相对位置 + 完整片段，已显式列明被替换的原行号）|
| 是否真的零 git 命令 | 是；"保存检查点 / 看一眼 diff" 替代 commit |
| 任务粒度 2-5 分钟 | 8 个 Task，每个含 2-6 个 checkbox 小步 |
| 测试是否先红后绿 | Task 2/3、Task 4/5 各自一对红→绿 |
| Smoke fallback | Task 8 末尾给了无 ANTHROPIC_API_KEY 的降级路径 |

**Inline 修复记录：** 自查中无发现新问题；唯一一处微调是 Task 6.6 显式用 `...` 占位提醒"其余字段保留"，避免读计划的人误以为要重写整个 payload。该 `...` 已附带显式说明"`...` 占位仅示意，实际保留 spec 列出的全部既有字段"，不算占位符违规。
