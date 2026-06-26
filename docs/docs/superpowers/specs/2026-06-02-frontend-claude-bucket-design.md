# 前端 /crops 增加 Claude 平行路径 + Qwen 路径回读 output/qwen/

## 背景

上一份 spec（`2026-06-02-cropped-image-backend-switch-design.md`）让 `test_recognize.py` 把 sidecar 写到 `output/<backend>/<stem>.result.json`，分别落 `output/qwen/` 和 `output/claude/`。但前端 `test/frontend/app.py` 里 3 个 endpoint（`/api/crops`、`/api/sheets`、`/api/masked`）仍硬编码读 `pdf_processor/cropped_image/output/` 扁平路径：

- `/api/crops`：line 363 `sidecar = CROPS_RESULT_DIR / (stem + ".result.json")`
- `/api/sheets`：line 424 同上
- `/api/masked`：line 492 同上

结果：

1. **新跑的 Qwen 结果在前端看不到**（写到了 `output/qwen/`，但前端只 glob 扁平 `output/`）
2. **Claude 结果完全没地方看**
3. 历史上 19 个扁平 sidecar（Task 6 之前的 Qwen 产物）还在 `output/` 下，要继续兼容

## 目标

- 新增独立的 Claude 展示链路：`/crops_claude`、`/masked_claude` 两个页面，背后 `/api/crops_claude`、`/api/sheets_claude`、`/api/masked_claude` 三个 endpoint，只读 `output/claude/`
- Qwen 现有 3 个 endpoint 改成"同时读 `output/` 扁平和 `output/qwen/` 桶"，同 stem 撞名时取 mtime 新的那份；外部 URL 与返回字段结构不变
- 共享 `crops.html` / `masked.html` 模板（不复制），通过 Jinja context 注入 API URL 与 badge 文案
- 顶部加 backend badge（写死 "Qwen" / "Claude"，不带具体型号）+ 跨页面链接，方便切换查看

## 非目标

- 不引入"同一页面同时展示 Qwen 与 Claude 对比"的视图（属于另一个产品方向）
- 不物理迁移 19 个扁平 sidecar 文件（让"双源读 + mtime 优先"在代码层透明处理）
- 不修改 `test_recognize.py`（写路径已经分桶，无需再动）
- 不动 `/probes`、`/loop` 等其他前端路由
- 不动 `crops.html` / `masked.html` 的视觉布局与渲染逻辑，仅做最小化的 API URL 参数化 + 顶部加一段 badge/link

## 设计

### 1. 后端：抽 3 个共享 helper + 6 个新增项

**改造现有 3 个 endpoint** 改用 helper：

```python
def _read_sidecar_for_stem(stem: str, result_dirs: list[Path]) -> dict | None:
    """在多个 result_dirs 里找 <stem>.result.json，取 mtime 最新的那份解析返回。
    None 表示哪里都没找到。解析失败返回 {"_parse_error": str}。"""
    candidates = []
    for d in result_dirs:
        p = d / f"{stem}.result.json"
        if p.exists():
            candidates.append(p)
    if not candidates:
        return None
    chosen = max(candidates, key=lambda p: p.stat().st_mtime)
    try:
        return json.loads(chosen.read_text(encoding="utf-8"))
    except Exception as e:
        return {"_parse_error": str(e)}
```

helper 函数三个：

```python
def _build_crops_items(image_dir, masked_image_dir, result_dirs, spec_dir, gt_loader): ...
def _build_sheets_items(image_dir, result_dirs, gt_truth_dir): ...
def _build_masked_items(masked_image_dir, result_dirs, gt_truth_dir): ...
```

每个 helper 内部用 `_read_sidecar_for_stem(stem, result_dirs)` 取 sidecar，其他逻辑（GT 加载、URL 拼接、payload 组装）从现有 endpoint 原样搬。

**Qwen endpoints**（行为变化：现在能看到 `output/qwen/` 里新跑的结果）：

```python
@app.route("/api/crops")
def api_crops():
    return jsonify(_build_crops_items(
        CROPS_IMAGE_DIR, CROPS_MASKED_IMAGE_DIR,
        [CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR],   # ← 两源
        CROPS_SPEC_DIR, _load_gt_for_stem,
    ))
```

`/api/sheets`、`/api/masked` 同理传双源列表。

**Claude endpoints**（新增）：

```python
@app.route("/api/crops_claude")
def api_crops_claude():
    return jsonify(_build_crops_items(
        CROPS_IMAGE_DIR, CROPS_MASKED_IMAGE_DIR,
        [CROPS_CLAUDE_RESULT_DIR],                    # ← 单源
        CROPS_SPEC_DIR, _load_gt_for_stem,
    ))

@app.route("/api/sheets_claude")
def api_sheets_claude(): ...

@app.route("/api/masked_claude")
def api_masked_claude(): ...
```

**新增常量**（紧跟 `CROPS_RESULT_DIR` 后）：

```python
CROPS_QWEN_RESULT_DIR = Path(app.config.get("CROPS_QWEN_RESULT_DIR") or
                             (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "output" / "qwen"))
CROPS_CLAUDE_RESULT_DIR = Path(app.config.get("CROPS_CLAUDE_RESULT_DIR") or
                               (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "output" / "claude"))
```

`create_app(...)` 签名同步加两个可选参数 `crops_qwen_result_dir=None, crops_claude_result_dir=None`，写进 `app.config`（供测试 fixture 注入）。

**新增页面路由**：

```python
@app.route("/crops_claude")
def crops_claude_page():
    return render_template("crops.html",
                           api_crops_url="/api/crops_claude",
                           api_sheets_url="/api/sheets_claude",
                           backend_label="Claude",
                           other_page_url="/crops",
                           other_page_text="切到 Qwen 视图")

@app.route("/masked_claude")
def masked_claude_page():
    return render_template("masked.html",
                           api_masked_url="/api/masked_claude",
                           backend_label="Claude",
                           other_page_url="/masked",
                           other_page_text="切到 Qwen 视图")
```

**修改既有页面路由** 也传 context（保持默认值即可不破坏行为）：

```python
@app.route("/crops")
def crops_page():
    return render_template("crops.html",
                           api_crops_url="/api/crops",
                           api_sheets_url="/api/sheets",
                           backend_label="Qwen",
                           other_page_url="/crops_claude",
                           other_page_text="切到 Claude 视图")

@app.route("/masked")
def masked_page():
    return render_template("masked.html",
                           api_masked_url="/api/masked",
                           backend_label="Qwen",
                           other_page_url="/masked_claude",
                           other_page_text="切到 Claude 视图")
```

### 2. 模板改动（最小化）

**`crops.html`**：

- `<head>` 里某处加：
  ```html
  <script>
    const API_CROPS_URL  = "{{ api_crops_url|default('/api/crops') }}";
    const API_SHEETS_URL = "{{ api_sheets_url|default('/api/sheets') }}";
  </script>
  ```
- JS 里所有 `fetch("/api/crops")` → `fetch(API_CROPS_URL)`；所有 `fetch("/api/sheets")` → `fetch(API_SHEETS_URL)`
- topbar 里 `<h1>按 sheet 聚合 · Crops</h1>` 后面追加：
  ```html
  <span class="badge">backend: {{ backend_label|default('Qwen') }}</span>
  <a href="{{ other_page_url|default('/crops_claude') }}" class="hint">{{ other_page_text|default('切到 Claude 视图') }}</a>
  ```

**`masked.html`**：同模式，加 `API_MASKED_URL` + badge + link。

默认值 `default('/api/crops')` 等于现有硬编码 URL，确保即便上游忘传 context 也能跑（且跑出的就是 Qwen 行为）。

### 3. 测试

**新增** `test/tests/test_frontend.py`（不动既有 187 行测试）：

| 测试 | 验证 |
|---|---|
| `test_api_crops_qwen_reads_both_flat_and_qwen_dir` | 在临时 `output/` 放老文件 stem=A、在 `output/qwen/` 放 stem=B → `/api/crops` 返回 2 条 |
| `test_api_crops_qwen_mtime_wins_on_collision` | 同 stem 在两个目录都存在 → 取 mtime 新的（用 `os.utime` 强制设置） |
| `test_api_crops_claude_reads_only_claude_dir` | 在 `output/` 和 `output/qwen/` 都放 stem=A，`output/claude/` 不放 → `/api/crops_claude` 返回 0 条 |
| `test_api_sheets_claude_reads_claude_dir` | 注入 `output/claude/` 临时目录、放 stem=1_xxx → `/api/sheets_claude` 含 sheet 1 |
| `test_api_masked_claude_reads_claude_dir` | 类似上 |
| `test_crops_claude_page_uses_claude_api_url` | GET `/crops_claude` → HTML 含 `/api/crops_claude` 和 `Claude` badge |
| `test_crops_page_still_uses_default_api_url` | 回归：GET `/crops` → HTML 含 `/api/crops` 和 `Qwen` badge（非 `/api/crops_claude`） |
| `test_masked_claude_page_uses_claude_api_url` | 类似 |

总计 8 个新测试。注入临时目录用 `create_app(crops_result_dir=..., crops_qwen_result_dir=..., crops_claude_result_dir=...)`。

### 4. 文件改动清单

| 文件 | 操作 | 改动内容 |
|---|---|---|
| `test/frontend/app.py` | 修改 | 抽 `_read_sidecar_for_stem` + 3 个 `_build_*_items` helper；改 3 个既有 endpoint 用 helper；加 2 个新常量、6 个新路由、修改 2 个既有页面路由传 context；`create_app(...)` 加 2 个参数 |
| `test/frontend/templates/crops.html` | 修改 | 加 `API_CROPS_URL` `API_SHEETS_URL` 两个 JS 常量；替换 2 处 fetch URL；topbar 加 badge + link |
| `test/frontend/templates/masked.html` | 修改 | 加 `API_MASKED_URL`；替换 1 处 fetch URL；topbar 加 badge + link |
| `test/tests/test_frontend.py` | 修改 | 末尾追加 8 个新测试（不动既有） |

预计代码净增 ~150 行（含 helper 提取与测试），无新增文件。

### 5. 数据流图

```
Qwen 路径：
  浏览器 GET /crops
    ↓ 渲染 crops.html  (context: api_crops_url=/api/crops, backend=Qwen)
  浏览器 fetch(/api/crops)
    ↓ _build_crops_items([output/, output/qwen/])
    ↓ 每 stem 在两目录查找，mtime 新的胜出
    返回 JSON → 渲染

Claude 路径：
  浏览器 GET /crops_claude
    ↓ 渲染 crops.html  (context: api_crops_url=/api/crops_claude, backend=Claude)
  浏览器 fetch(/api/crops_claude)
    ↓ _build_crops_items([output/claude/])
    返回 JSON → 渲染
```

模板复用：同一份 `crops.html`，仅 fetch URL 和 badge 不同。

## 风险与回退

- **风险 1**：`/api/crops` 双源读取改变了既有 endpoint 的行为（之前只读 `output/`，现在加了 `output/qwen/`）。
  - **缓解**：新增 `test_api_crops_qwen_reads_both_flat_and_qwen_dir` 锁定新行为；既有 187 行测试只验证扁平路径的返回，不会因双源而 break（除非测试 fixture 触发了 `output/qwen/` 路径，但 fixture 都是临时目录，默认空）。
- **风险 2**：模板改动若漏改某处 fetch，可能让 Qwen 页面意外走 Claude endpoint。
  - **缓解**：`test_crops_page_still_uses_default_api_url` 用 substring 断言保证 `/crops` 渲染出的 HTML 不包含 `/api/crops_claude`。
- **风险 3**：Jinja `default()` 过滤器若上游传了空字符串（如 `api_crops_url=""`），不会触发默认值。
  - **缓解**：路由代码显式传非空字符串；测试覆盖。
- **回退**：所有改动集中在 4 个文件，删掉新增的 helper + 新路由 + 模板 `script` 块即可还原（项目非 git，依赖编辑器历史或手工备份）。

## 验证

- `pytest tests/test_frontend.py -v` → 既有 187 行测试全绿（无回归），新 8 个测试全绿
- `pytest tests/ -q` → 与本次 spec 实施前数字基线一致 + 新 8 个绿
- 启动 `python -m loop serve`，浏览器访问：
  - `/crops` → 顶部 `[backend: Qwen]` + `切到 Claude 视图` 链接，能看到所有 Qwen 结果（含 `output/qwen/1_Illumination.result.json`）
  - `/crops_claude` → 顶部 `[backend: Claude]` + `切到 Qwen 视图` 链接，能看到 `output/claude/1_Illumination.result.json`
  - `/masked`、`/masked_claude` 同样可达
