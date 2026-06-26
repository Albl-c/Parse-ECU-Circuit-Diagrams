# 前端 /crops 增加 Claude 平行路径 + Qwen 双源回读 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 前端新增 `/crops_claude`、`/masked_claude` 平行页面（背后 3 个新 `/api/*_claude` endpoint 只读 `output/claude/`）；同时让现有 Qwen 3 个 endpoint 改成同时读 `output/`（扁平历史文件）与 `output/qwen/`（新桶），mtime 新者胜出。共享 `crops.html` / `masked.html` 模板，通过 Jinja context 注入 API URL + backend badge + 跨页面链接。

**Architecture:** 抽一个模块级纯函数 `_read_sidecar_for_stem(stem, result_dirs)` 处理多目录查找 + mtime 仲裁；3 个既有 endpoint 重构成内部 `_*_impl(result_dirs)` 接受目录列表；3 个新 Claude endpoint 直接复用 impl 传单元素列表；2 个新页面路由复用现有模板传不同 context。

**Tech Stack:** Python Flask, Jinja2, pytest, 临时目录 fixture（`tmp_path`）。无新增依赖。

**Spec:** `/home/chenxinyu/cl/docs/superpowers/specs/2026-06-02-frontend-claude-bucket-design.md`（已批准，不可改）。

**环境备注：** `cl` 非 git 仓库，"commit" 替换为"保存检查点 / 看一眼 diff"。venv 入口：`cd /home/chenxinyu/cl/test && source venv/bin/activate`。当前 pytest 基线：103 passed / 3 既有 failed（`test_build_all_writes_11_files`、`test_parse_only_splits`、`test_refine_end_to_end_mocked`，与本任务无关，**不要修**）。

---

## File Structure

### Modify

| 文件 | 职责 |
|---|---|
| `/home/chenxinyu/cl/test/frontend/app.py` | 新增 `_read_sidecar_for_stem` 模块级 helper；`create_app(...)` 加 `crops_qwen_result_dir` / `crops_claude_result_dir` 两个参数；新增 `CROPS_QWEN_RESULT_DIR` / `CROPS_CLAUDE_RESULT_DIR` 常量；把 `/api/crops`、`/api/sheets`、`/api/masked` 三个 endpoint 抽 `_impl(result_dirs)` + 接受目录列表；新增 `/api/crops_claude`、`/api/sheets_claude`、`/api/masked_claude` 三个 endpoint；现有 `/crops`、`/masked` 页面路由改成传 Jinja context；新增 `/crops_claude`、`/masked_claude` 两个页面路由 |
| `/home/chenxinyu/cl/test/frontend/templates/crops.html` | 顶部加 `<script>` 块定义 `API_SHEETS_URL` 常量；替换 1 处 `fetch('/api/sheets')` → `fetch(API_SHEETS_URL)`；topbar 内 `<h1>` 后追加 badge + 跨页面链接 |
| `/home/chenxinyu/cl/test/frontend/templates/masked.html` | 同上模式：定义 `API_MASKED_URL` 常量；替换 1 处 `fetch("/api/masked")`；topbar 加 badge + 链接 |
| `/home/chenxinyu/cl/test/tests/test_frontend.py` | 末尾追加 ~10 个新测试（不动既有 187 行） |

### Create

无新增文件。

### Read-only references

- `/home/chenxinyu/cl/test/frontend/app.py:299-518`（/crops + /masked 全块，重构对象）
- `/home/chenxinyu/cl/test/frontend/templates/crops.html:96-105`（topbar 结构）与 `:373`（仅有的 fetch）
- `/home/chenxinyu/cl/test/frontend/templates/masked.html:57-65`（topbar 结构）与 `:198`（仅有的 fetch）

---

## Key Design Decisions（来自 spec，固化在此避免漂移）

1. **helper 颗粒度**：`_read_sidecar_for_stem` 是模块级纯函数（易测）；`_api_*_impl(result_dirs)` 仍是 `create_app` 内嵌函数（需要访问 `CROPS_IMAGE_DIR` / `GT_TRUTH_DIR` / `_load_gt_for_stem` 等闭包变量，模块级会带太长参数表）。
2. **Qwen endpoint 双源** = `[CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR]`；**Claude endpoint 单源** = `[CROPS_CLAUDE_RESULT_DIR]`。同 stem 撞名取 mtime 新者。
3. **模板复用** = 同一份 `crops.html` 由 `/crops` 与 `/crops_claude` 共用；通过 Jinja context（`api_sheets_url` / `backend_label` / `other_page_url` / `other_page_text`）切换 API 与文案，**默认值** = Qwen 行为（保证未传 context 时回退兼容）。
4. **crops.html 实际只调用 `/api/sheets`**（不调 `/api/crops`，已 grep 确认）。所以模板只需替换 1 处 fetch，**spec 里写 2 处是误判**；本计划按实际 1 处实施。`/api/crops` endpoint 仍按 spec 抽 helper + 加 `_claude` 版本（供未来或其他客户端使用，且 endpoint 必须存在于后端测试）。
5. **既有 187 行测试不改不破**；新增测试用 `create_app(crops_qwen_result_dir=tmp_path, crops_claude_result_dir=tmp_path)` 注入。

---

## Tasks

### Task 1: 读基线 + 记录现有行为

- [ ] 读 `/home/chenxinyu/cl/test/frontend/app.py` 第 299-518 行（/crops + /masked 全块），心里有数 3 个 endpoint 各自的逻辑
- [ ] 读 `/home/chenxinyu/cl/test/frontend/templates/crops.html` 第 96-110 行（topbar + body 开头）与第 369-391 行（JS load() 函数）
- [ ] 读 `/home/chenxinyu/cl/test/frontend/templates/masked.html` 第 57-65 行与 195-205 行
- [ ] 跑基线：
  ```bash
  cd /home/chenxinyu/cl/test && source venv/bin/activate
  pytest tests/test_frontend.py -q
  ```
  记录数字（应该是 ~13 passed，全 frontend 测试都绿）
- [ ] 跑全量回归：
  ```bash
  pytest tests/ -q | tail -5
  ```
  应为 `103 passed, 3 failed`，3 红是历史遗留
- [ ] 保存检查点（无文件改动）

---

### Task 2: TDD `_read_sidecar_for_stem` 模块级 helper

> 这是一个纯函数：在多个目录里查 `<stem>.result.json`，命中多个时取 mtime 最新，解析返回。

- [ ] **Step 2.1：写失败测试** — 在 `/home/chenxinyu/cl/test/tests/test_frontend.py` 末尾追加：

```python


# ============ _read_sidecar_for_stem helper ============

from frontend.app import _read_sidecar_for_stem  # noqa: E402


def test_read_sidecar_none_when_no_dirs(tmp_path):
    assert _read_sidecar_for_stem("a", []) is None


def test_read_sidecar_none_when_not_found(tmp_path):
    d1 = tmp_path / "d1"; d1.mkdir()
    assert _read_sidecar_for_stem("a", [d1]) is None


def test_read_sidecar_finds_single_dir(tmp_path):
    d1 = tmp_path / "d1"; d1.mkdir()
    (d1 / "a.result.json").write_text(json.dumps({"x": 1}), encoding="utf-8")
    assert _read_sidecar_for_stem("a", [d1]) == {"x": 1}


def test_read_sidecar_mtime_newest_wins(tmp_path):
    import os
    d1 = tmp_path / "d1"; d1.mkdir()
    d2 = tmp_path / "d2"; d2.mkdir()
    (d1 / "a.result.json").write_text(json.dumps({"src": "d1"}), encoding="utf-8")
    (d2 / "a.result.json").write_text(json.dumps({"src": "d2"}), encoding="utf-8")
    # 强制 d2 比 d1 新
    os.utime(d1 / "a.result.json", (1000, 1000))
    os.utime(d2 / "a.result.json", (2000, 2000))
    assert _read_sidecar_for_stem("a", [d1, d2]) == {"src": "d2"}
    # 反过来：d1 更新 → 取 d1
    os.utime(d1 / "a.result.json", (3000, 3000))
    assert _read_sidecar_for_stem("a", [d1, d2]) == {"src": "d1"}


def test_read_sidecar_parse_error_returns_dict(tmp_path):
    d1 = tmp_path / "d1"; d1.mkdir()
    (d1 / "a.result.json").write_text("not json{{{", encoding="utf-8")
    result = _read_sidecar_for_stem("a", [d1])
    assert isinstance(result, dict)
    assert "_parse_error" in result
```

- [ ] **Step 2.2：跑测试确认失败**
  ```bash
  cd /home/chenxinyu/cl/test && source venv/bin/activate
  pytest tests/test_frontend.py::test_read_sidecar_none_when_no_dirs -q
  ```
  期望：`ImportError: cannot import name '_read_sidecar_for_stem' from 'frontend.app'`（或类似 attribute error）

- [ ] **Step 2.3：实现 helper** — 编辑 `/home/chenxinyu/cl/test/frontend/app.py`，在 `_default_paths()` 函数定义之后、`create_app(...)` 之前（约 line 32 与 line 34 之间），插入：

```python
def _read_sidecar_for_stem(stem: str, result_dirs: list[Path]) -> dict | None:
    """在多个 result_dirs 里找 <stem>.result.json，取 mtime 最新的那份解析返回。

    Returns:
        None  —— 所有目录都没找到
        dict —— 成功解析的 JSON 内容；若解析失败返回 {"_parse_error": str(e)}
    """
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

- [ ] **Step 2.4：跑测试确认全绿**
  ```bash
  pytest tests/test_frontend.py -k "read_sidecar" -q
  ```
  期望：5 个测试全绿

- [ ] **Step 2.5：跑全量 frontend 测试** — 确认 helper 加入未破坏既有测试
  ```bash
  pytest tests/test_frontend.py -q
  ```
  期望：原 13 + 新 5 = 18 全绿（如果原数不是 13，按实际数 +5）

- [ ] 保存检查点

---

### Task 3: 重构 3 个既有 endpoint 改用 helper + 接受目录列表 + Qwen 双源

> 不改 endpoint URL、不改返回结构；行为变化仅在于：`/api/crops` `/api/sheets` `/api/masked` 现在能同时读 `output/` 与 `output/qwen/`。

- [ ] **Step 3.1：先写新行为的失败测试** — 在 `tests/test_frontend.py` 末尾追加：

```python


# ============ Qwen endpoints 双源读取 ============

def _make_crops_app_with_qwen(tmp_path):
    """构造同时有 output/ 与 output/qwen/ 的环境。"""
    crops_root = tmp_path / "crops"
    img = crops_root / "image"; img.mkdir(parents=True)
    masked = crops_root / "image_masked"; masked.mkdir()
    out = crops_root / "output"; out.mkdir()
    out_qwen = out / "qwen"; out_qwen.mkdir()
    spec = crops_root / "mask_specs"; spec.mkdir()
    app = create_app(
        result_dir=tmp_path / "result",
        archived_dir=tmp_path / "archived",
        crops_image_dir=img,
        crops_masked_image_dir=masked,
        crops_result_dir=out,
        crops_qwen_result_dir=out_qwen,
        crops_spec_dir=spec,
    )
    (tmp_path / "result").mkdir(exist_ok=True)
    (tmp_path / "archived").mkdir(exist_ok=True)
    return app, img, masked, out, out_qwen, spec


def test_api_crops_reads_both_flat_and_qwen_dir(tmp_path):
    app, img, _, out, out_qwen, _ = _make_crops_app_with_qwen(tmp_path)
    # stem=a 仅在扁平目录
    _make_png(img / "a.png")
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "flat"}}), encoding="utf-8")
    # stem=b 仅在 qwen 子目录
    _make_png(img / "b.png")
    (out_qwen / "b.result.json").write_text(json.dumps({"parsed_data": {"src": "qwen"}}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/crops").get_json()
    by_name = {i["name"]: i for i in items}
    assert "a" in by_name and "b" in by_name
    assert by_name["a"]["result"]["parsed_data"]["src"] == "flat"
    assert by_name["b"]["result"]["parsed_data"]["src"] == "qwen"


def test_api_crops_qwen_dir_wins_on_collision_when_newer(tmp_path):
    import os
    app, img, _, out, out_qwen, _ = _make_crops_app_with_qwen(tmp_path)
    _make_png(img / "a.png")
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "flat"}}), encoding="utf-8")
    (out_qwen / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "qwen"}}), encoding="utf-8")
    os.utime(out / "a.result.json", (1000, 1000))
    os.utime(out_qwen / "a.result.json", (2000, 2000))

    client = app.test_client()
    items = client.get("/api/crops").get_json()
    by_name = {i["name"]: i for i in items}
    assert by_name["a"]["result"]["parsed_data"]["src"] == "qwen"  # newer wins


def test_api_sheets_reads_both_dirs(tmp_path):
    app, img, _, out, out_qwen, _ = _make_crops_app_with_qwen(tmp_path)
    _make_png(img / "1_a.png")
    _make_png(img / "1_b.png")
    (out / "1_a.result.json").write_text(json.dumps({"parsed_data": {"interfaces": []}}), encoding="utf-8")
    (out_qwen / "1_b.result.json").write_text(json.dumps({"parsed_data": {"interfaces": []}}), encoding="utf-8")

    client = app.test_client()
    sheets = client.get("/api/sheets").get_json()
    by_sid = {s["sheet_id"]: s for s in sheets}
    assert "1" in by_sid
    crops_by_name = {c["name"]: c for c in by_sid["1"]["crops"]}
    assert crops_by_name["1_a"]["result"] is not None  # 来自扁平
    assert crops_by_name["1_b"]["result"] is not None  # 来自 qwen 子目录


def test_api_masked_reads_both_dirs(tmp_path):
    app, _, masked, out, out_qwen, _ = _make_crops_app_with_qwen(tmp_path)
    _make_png(masked / "a.png")
    _make_png(masked / "b.png")
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {}}), encoding="utf-8")
    (out_qwen / "b.result.json").write_text(json.dumps({"parsed_data": {}}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/masked").get_json()
    by_name = {i["name"]: i for i in items}
    assert by_name["a"]["result"] is not None
    assert by_name["b"]["result"] is not None
```

- [ ] **Step 3.2：跑测试确认失败**
  ```bash
  pytest tests/test_frontend.py -k "reads_both or wins_on_collision" -q
  ```
  期望：4 个测试全红（因为 `create_app` 还没接受 `crops_qwen_result_dir=` 参数，会 `TypeError`）

- [ ] **Step 3.3：改 `create_app(...)` 签名** — 编辑 `app.py` 约 line 34-36，原签名：
  ```python
  def create_app(result_dir=None, archived_dir=None,
                 crops_image_dir=None, crops_masked_image_dir=None,
                 crops_result_dir=None, crops_spec_dir=None):
  ```
  改为：
  ```python
  def create_app(result_dir=None, archived_dir=None,
                 crops_image_dir=None, crops_masked_image_dir=None,
                 crops_result_dir=None, crops_spec_dir=None,
                 crops_qwen_result_dir=None, crops_claude_result_dir=None):
  ```

- [ ] **Step 3.4：app.config 加 2 个 key** — 约 line 54-58 的 app.config 块末尾追加：
  ```python
      app.config["CROPS_QWEN_RESULT_DIR"] = crops_qwen_result_dir
      app.config["CROPS_CLAUDE_RESULT_DIR"] = crops_claude_result_dir
  ```

- [ ] **Step 3.5：加 2 个新常量** — 约 line 309-312 的 CROPS_*_DIR 常量块下面追加：
  ```python
      CROPS_QWEN_RESULT_DIR = Path(app.config.get("CROPS_QWEN_RESULT_DIR") or
                                   (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "output" / "qwen"))
      CROPS_CLAUDE_RESULT_DIR = Path(app.config.get("CROPS_CLAUDE_RESULT_DIR") or
                                     (PROJECT_ROOT / "pdf_processor" / "cropped_image" / "output" / "claude"))
  ```

- [ ] **Step 3.6：把 `/api/crops` 改用 helper + 双源** — 找到第 348-396 行的 `api_crops()` 函数。**完整替换为**：

```python
    def _api_crops_impl(result_dirs: list[Path]):
        # 同时枚举 image/ 和 image_masked/，按 stem 取并集
        raw_map = {}
        if CROPS_IMAGE_DIR.exists():
            for png in CROPS_IMAGE_DIR.glob("*.png"):
                raw_map[png.stem] = png.name
        masked_map = {}
        if CROPS_MASKED_IMAGE_DIR.exists():
            for png in CROPS_MASKED_IMAGE_DIR.glob("*.png"):
                masked_map[png.stem] = png.name

        items = []
        for stem in sorted(set(raw_map) | set(masked_map)):
            result = _read_sidecar_for_stem(stem, result_dirs)

            raw_name = raw_map.get(stem)
            masked_name = masked_map.get(stem)
            image_url = f"/crops/image/{raw_name}" if raw_name else None
            masked_image_url = (f"/crops/image_masked/{masked_name}"
                                if masked_name else None)

            spec_file = CROPS_SPEC_DIR / (stem + ".json")
            mask_rect_count = 0
            if spec_file.exists():
                try:
                    sd = json.loads(spec_file.read_text(encoding="utf-8"))
                    mask_rect_count = len(sd.get("rects") or [])
                except Exception:
                    mask_rect_count = 0

            sheet_id, gt = _load_gt_for_stem(stem)
            items.append({
                "name": stem,
                "image_url": image_url,
                "masked_image_url": masked_image_url,
                "mask_rect_count": mask_rect_count,
                "result": result,
                "sheet_id": sheet_id,
                "gt": gt,
            })
        return jsonify(items)

    @app.route("/api/crops")
    def api_crops():
        return _api_crops_impl([CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR])
```

- [ ] **Step 3.7：把 `/api/sheets` 改用 helper + 双源** — 找到第 398-460 行的 `api_sheets()` 函数。**完整替换为**：

```python
    def _api_sheets_impl(result_dirs: list[Path]):
        """按 stem 首段数字聚合，把同一序号下所有 crop 的模型输出 union 起来。"""
        if not CROPS_IMAGE_DIR.exists():
            return jsonify([])

        by_sheet: dict[str, list[str]] = {}
        for png in CROPS_IMAGE_DIR.glob("*.png"):
            stem = png.stem
            parts = stem.split("_", 1)
            if not parts[0].isdigit():
                continue
            by_sheet.setdefault(parts[0], []).append(stem)

        items = []
        for sid in sorted(by_sheet.keys(), key=int):
            crops_info = []
            predicted_rows = []
            for stem in sorted(by_sheet[sid]):
                result = _read_sidecar_for_stem(stem, result_dirs)

                crops_info.append({
                    "name": stem,
                    "image_url": f"/crops/image/{stem}.png",
                    "result": result,
                })

                if result and not result.get("_parse_error"):
                    parsed = result.get("parsed_data") or {}
                    rows = parsed.get("interfaces")
                    if isinstance(rows, list):
                        for row in rows:
                            if isinstance(row, dict):
                                predicted_rows.append({**row, "_source": stem})

            truth = None
            gt_path = GT_TRUTH_DIR / f"{sid}.json"
            if gt_path.exists():
                try:
                    truth = json.loads(gt_path.read_text(encoding="utf-8"))
                except Exception as e:
                    truth = {"_parse_error": str(e)}

            items.append({
                "sheet_id": sid,
                "truth": truth,
                "crops": crops_info,
                "predicted_rows": predicted_rows,
            })
        return jsonify(items)

    @app.route("/api/sheets")
    def api_sheets():
        return _api_sheets_impl([CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR])
```

- [ ] **Step 3.8：把 `/api/masked` 改用 helper + 双源** — 找到第 485-518 行的 `api_masked()` 函数。**完整替换为**：

```python
    def _api_masked_impl(result_dirs: list[Path]):
        items = []
        if not CROPS_MASKED_IMAGE_DIR.exists():
            return jsonify(items)
        for png in sorted(CROPS_MASKED_IMAGE_DIR.glob("*.png")):
            stem = png.stem
            result = _read_sidecar_for_stem(stem, result_dirs)

            sheet_id = stem.split("_", 1)[0]
            gt = None
            if sheet_id.isdigit():
                gtf = GT_TRUTH_DIR / f"{sheet_id}.json"
                if gtf.exists():
                    try:
                        gt = json.loads(gtf.read_text(encoding="utf-8"))
                    except Exception as e:
                        gt = {"_parse_error": str(e)}

            items.append({
                "name": stem,
                "image_url": f"/crops/image_masked/{png.name}",
                "sheet_id": sheet_id if sheet_id.isdigit() else None,
                "result": result,
                "gt": gt,
            })
        return jsonify(items)

    @app.route("/api/masked")
    def api_masked():
        return _api_masked_impl([CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR])
```

- [ ] **Step 3.9：跑测试确认全绿**
  ```bash
  pytest tests/test_frontend.py -q
  ```
  期望：既有 13 + Task 2 加的 5 + Task 3 加的 4 = 22 全绿；既有 187 行测试**全部**仍然过

- [ ] **Step 3.10：全量回归**
  ```bash
  pytest tests/ -q | tail -5
  ```
  期望：基线 103 + 本任务总加 9 = 112 passed / 3 failed

- [ ] 保存检查点

---

### Task 4: 加 3 个 Claude API endpoint

- [ ] **Step 4.1：写失败测试** — 在 `tests/test_frontend.py` 末尾追加：

```python


# ============ Claude API endpoints ============

def _make_crops_app_with_claude(tmp_path):
    """构造带 output/claude/ 的环境。"""
    crops_root = tmp_path / "crops"
    img = crops_root / "image"; img.mkdir(parents=True)
    masked = crops_root / "image_masked"; masked.mkdir()
    out = crops_root / "output"; out.mkdir()
    out_claude = out / "claude"; out_claude.mkdir()
    spec = crops_root / "mask_specs"; spec.mkdir()
    app = create_app(
        result_dir=tmp_path / "result",
        archived_dir=tmp_path / "archived",
        crops_image_dir=img,
        crops_masked_image_dir=masked,
        crops_result_dir=out,
        crops_claude_result_dir=out_claude,
        crops_spec_dir=spec,
    )
    (tmp_path / "result").mkdir(exist_ok=True)
    (tmp_path / "archived").mkdir(exist_ok=True)
    return app, img, masked, out, out_claude, spec


def test_api_crops_claude_reads_only_claude_dir(tmp_path):
    app, img, _, out, out_claude, _ = _make_crops_app_with_claude(tmp_path)
    _make_png(img / "a.png")
    # 老扁平有 a，不应被 claude endpoint 看到
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "flat"}}), encoding="utf-8")
    # claude 桶里有自己的 a
    (out_claude / "a.result.json").write_text(json.dumps({"parsed_data": {"src": "claude"}}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/crops_claude").get_json()
    by_name = {i["name"]: i for i in items}
    assert by_name["a"]["result"]["parsed_data"]["src"] == "claude"


def test_api_crops_claude_empty_when_no_claude_sidecar(tmp_path):
    app, img, _, out, _, _ = _make_crops_app_with_claude(tmp_path)
    _make_png(img / "a.png")
    (out / "a.result.json").write_text(json.dumps({"parsed_data": {}}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/crops_claude").get_json()
    by_name = {i["name"]: i for i in items}
    # 图存在，但 claude 桶没 sidecar → result 字段是 None
    assert "a" in by_name
    assert by_name["a"]["result"] is None


def test_api_sheets_claude_reads_only_claude_dir(tmp_path):
    app, img, _, out, out_claude, _ = _make_crops_app_with_claude(tmp_path)
    _make_png(img / "1_a.png")
    (out / "1_a.result.json").write_text(json.dumps({"parsed_data": {"interfaces": [{"a": 1}]}}), encoding="utf-8")
    (out_claude / "1_a.result.json").write_text(json.dumps({"parsed_data": {"interfaces": [{"c": 1}]}}), encoding="utf-8")

    client = app.test_client()
    sheets = client.get("/api/sheets_claude").get_json()
    by_sid = {s["sheet_id"]: s for s in sheets}
    assert "1" in by_sid
    # predicted_rows 来自 claude 而非 flat
    assert by_sid["1"]["predicted_rows"][0].get("c") == 1


def test_api_masked_claude_reads_only_claude_dir(tmp_path):
    app, _, masked, out, out_claude, _ = _make_crops_app_with_claude(tmp_path)
    _make_png(masked / "a.png")
    (out / "a.result.json").write_text(json.dumps({"src": "flat"}), encoding="utf-8")
    (out_claude / "a.result.json").write_text(json.dumps({"src": "claude"}), encoding="utf-8")

    client = app.test_client()
    items = client.get("/api/masked_claude").get_json()
    by_name = {i["name"]: i for i in items}
    assert by_name["a"]["result"]["src"] == "claude"
```

- [ ] **Step 4.2：跑测试确认失败**
  ```bash
  pytest tests/test_frontend.py -k "_claude" -q
  ```
  期望：4 个 404（没注册路由）。Flask 对未注册 endpoint 返回 404，但 `.get_json()` 会拿到 None，断言 `by_name["a"]` 会 KeyError —— 总之全红。

- [ ] **Step 4.3：注册 3 个 Claude endpoint** — 在 `/api/masked` 路由（上一任务改完后的结尾）紧接着追加：

```python
    @app.route("/api/crops_claude")
    def api_crops_claude():
        return _api_crops_impl([CROPS_CLAUDE_RESULT_DIR])

    @app.route("/api/sheets_claude")
    def api_sheets_claude():
        return _api_sheets_impl([CROPS_CLAUDE_RESULT_DIR])

    @app.route("/api/masked_claude")
    def api_masked_claude():
        return _api_masked_impl([CROPS_CLAUDE_RESULT_DIR])
```

放在哪：找到 Task 3 完成后 `def api_masked():` 函数体（return）的下一空行，插入上面 9 行。

- [ ] **Step 4.4：跑测试确认全绿**
  ```bash
  pytest tests/test_frontend.py -k "_claude" -q
  ```
  期望：4 全绿

- [ ] **Step 4.5：全量回归**
  ```bash
  pytest tests/ -q | tail -5
  ```
  期望：基线 103 + Task 2 (5) + Task 3 (4) + Task 4 (4) = 116 passed / 3 failed

- [ ] 保存检查点

---

### Task 5: 加 `/crops_claude` 与 `/masked_claude` 页面路由 + Qwen 页面路由传 context

- [ ] **Step 5.1：找到 `/crops` 页面路由**（约 line 314-316），原：
  ```python
      @app.route("/crops")
      def crops_page():
          return render_template("crops.html")
  ```
  替换为：
  ```python
      @app.route("/crops")
      def crops_page():
          return render_template("crops.html",
                                 api_sheets_url="/api/sheets",
                                 backend_label="Qwen",
                                 other_page_url="/crops_claude",
                                 other_page_text="切到 Claude 视图")

      @app.route("/crops_claude")
      def crops_claude_page():
          return render_template("crops.html",
                                 api_sheets_url="/api/sheets_claude",
                                 backend_label="Claude",
                                 other_page_url="/crops",
                                 other_page_text="切到 Qwen 视图")
  ```

- [ ] **Step 5.2：找到 `/masked` 页面路由**（约 line 481-483），原：
  ```python
      @app.route("/masked")
      def masked_page():
          return render_template("masked.html")
  ```
  替换为：
  ```python
      @app.route("/masked")
      def masked_page():
          return render_template("masked.html",
                                 api_masked_url="/api/masked",
                                 backend_label="Qwen",
                                 other_page_url="/masked_claude",
                                 other_page_text="切到 Claude 视图")

      @app.route("/masked_claude")
      def masked_claude_page():
          return render_template("masked.html",
                                 api_masked_url="/api/masked_claude",
                                 backend_label="Claude",
                                 other_page_url="/masked",
                                 other_page_text="切到 Qwen 视图")
  ```

- [ ] **Step 5.3：先不写测试，因为模板还没用 context** — 直接跑回归
  ```bash
  pytest tests/test_frontend.py -q
  ```
  期望：仍 22 绿（Task 2-4 累计），新增页面路由不影响测试

- [ ] **Step 5.4：sanity 检查 4 个页面路由都返回 200** — 临时手测
  ```bash
  python -c "
  import sys; sys.path.insert(0, '.')
  from frontend.app import create_app
  app = create_app()
  c = app.test_client()
  for path in ['/crops', '/crops_claude', '/masked', '/masked_claude']:
      r = c.get(path)
      print(f'{path}: {r.status_code}')
  "
  ```
  期望：4 个 `200`

- [ ] 保存检查点

---

### Task 6: 改 `crops.html` 模板（API URL + badge + 链接）

- [ ] **Step 6.1：找到第 110 行附近 `<script>` 开头** — 在 `<script>` 的下一行（line 111 之后）插入：

```javascript
    const API_SHEETS_URL = "{{ api_sheets_url|default('/api/sheets') }}";
```

具体上下文：替换前
```javascript
  <script>
    const $ = (id) => document.getElementById(id);
```
替换后：
```javascript
  <script>
    const API_SHEETS_URL = "{{ api_sheets_url|default('/api/sheets') }}";
    const $ = (id) => document.getElementById(id);
```

- [ ] **Step 6.2：替换 fetch URL** — 找到第 373 行（在 `async function load()` 内）：
  原：
  ```javascript
        const r = await fetch('/api/sheets');
  ```
  改为：
  ```javascript
        const r = await fetch(API_SHEETS_URL);
  ```

- [ ] **Step 6.3：topbar 加 badge + 跨页链接** — 找到第 97-105 行 topbar 块：
  ```html
    <div class="topbar">
      <h1>按 sheet 聚合 · Crops</h1>
      <span class="hint">
        <code>cropped_image/image/&lt;N&gt;_*.png</code> 同序号裁块的模型输出汇总 vs
        <code>ground_truth/truth_table/&lt;N&gt;.json</code> 完整 GT
      </span>
      <button id="refresh-btn">刷新</button>
      <span id="count"></span>
    </div>
  ```
  替换为：
  ```html
    <div class="topbar">
      <h1>按 sheet 聚合 · Crops</h1>
      <span class="badge">backend: {{ backend_label|default('Qwen') }}</span>
      <a href="{{ other_page_url|default('/crops_claude') }}" class="hint">{{ other_page_text|default('切到 Claude 视图') }}</a>
      <span class="hint">
        <code>cropped_image/image/&lt;N&gt;_*.png</code> 同序号裁块的模型输出汇总 vs
        <code>ground_truth/truth_table/&lt;N&gt;.json</code> 完整 GT
      </span>
      <button id="refresh-btn">刷新</button>
      <span id="count"></span>
    </div>
  ```

- [ ] **Step 6.4：跑既有测试确认无回归**
  ```bash
  pytest tests/test_frontend.py -q
  ```
  期望：22 绿（模板改动不破坏 JSON API 测试）

- [ ] 保存检查点

---

### Task 7: 改 `masked.html` 模板

- [ ] **Step 7.1：找到 `<script>` 开头** — `masked.html` 内 `<script>` 块开头，类似 crops.html 第 110-111 行。
  先用 grep 定位：
  ```bash
  grep -n "<script>" /home/chenxinyu/cl/test/frontend/templates/masked.html
  ```
  在第一个 `<script>` 标签下一行插入：
  ```javascript
      const API_MASKED_URL = "{{ api_masked_url|default('/api/masked') }}";
  ```

- [ ] **Step 7.2：替换 fetch URL** — 第 198 行：
  原：
  ```javascript
          const r = await fetch("/api/masked");
  ```
  改为：
  ```javascript
          const r = await fetch(API_MASKED_URL);
  ```

- [ ] **Step 7.3：topbar 加 badge + 链接** — 第 58-65 行 topbar 块：
  ```html
    <div class="topbar">
      <h1>遮挡实验结果 · Masked</h1>
      <span class="hint">
        图源 <code>pdf_processor/cropped_image/image_masked/</code> ·
        跑测 <code>pdf_processor/cropped_image/test_recognize.py --masked &lt;name&gt; --prompt &lt;v&gt;</code>
      </span>
      <button id="refresh-btn">刷新</button>
  ```
  把 `<h1>` 后面追加 badge + link（注意：crops.html 已有 `.badge` 样式定义，masked.html 也有；如没有可直接复用 inline style）。检查 masked.html 是否有 `.badge` CSS class，没有的话用 `<span class="hint" style="background:#eef2f7;padding:2px 8px;border-radius:10px;">backend: Qwen</span>` 兜底。

  最简实现（不依赖额外 CSS）：替换为：
  ```html
    <div class="topbar">
      <h1>遮挡实验结果 · Masked</h1>
      <span class="hint" style="background:#eef2f7;padding:2px 8px;border-radius:10px;font-family:ui-monospace,monospace;">backend: {{ backend_label|default('Qwen') }}</span>
      <a href="{{ other_page_url|default('/masked_claude') }}" class="hint">{{ other_page_text|default('切到 Claude 视图') }}</a>
      <span class="hint">
        图源 <code>pdf_processor/cropped_image/image_masked/</code> ·
        跑测 <code>pdf_processor/cropped_image/test_recognize.py --masked &lt;name&gt; --prompt &lt;v&gt;</code>
      </span>
      <button id="refresh-btn">刷新</button>
  ```

- [ ] **Step 7.4：跑既有测试**
  ```bash
  pytest tests/test_frontend.py -q
  ```
  期望：22 绿

- [ ] 保存检查点

---

### Task 8: 加模板回归与切换测试

> 保证：(a) `/crops` 页面 HTML 里仍有 `/api/sheets` 和 `Qwen` badge；(b) `/crops_claude` 页面 HTML 里有 `/api/sheets_claude` 和 `Claude` badge；(c) 不互相串包。masked 同样。

- [ ] **Step 8.1：追加测试** — 在 `tests/test_frontend.py` 末尾追加：

```python


# ============ 模板 context 注入回归 ============

def test_crops_page_uses_default_qwen_api_url(client):
    """回归：/crops 默认行为 = 调 /api/sheets + Qwen badge。"""
    resp = client.get("/crops")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "/api/sheets" in html
    assert "/api/sheets_claude" not in html  # 不应串包到 claude endpoint
    assert "Qwen" in html


def test_crops_claude_page_uses_claude_api_url(client):
    resp = client.get("/crops_claude")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "/api/sheets_claude" in html
    assert "Claude" in html


def test_masked_page_uses_default_qwen_api_url(client):
    resp = client.get("/masked")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "/api/masked" in html
    assert "/api/masked_claude" not in html
    assert "Qwen" in html


def test_masked_claude_page_uses_claude_api_url(client):
    resp = client.get("/masked_claude")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "/api/masked_claude" in html
    assert "Claude" in html
```

- [ ] **Step 8.2：跑测试确认全绿**
  ```bash
  pytest tests/test_frontend.py -k "page_uses" -q
  ```
  期望：4 个全绿

- [ ] **Step 8.3：全量 frontend 测试**
  ```bash
  pytest tests/test_frontend.py -q
  ```
  期望：13 (既有) + 5 (Task 2) + 4 (Task 3) + 4 (Task 4) + 4 (Task 8) = 30 passed

- [ ] **Step 8.4：全量回归**
  ```bash
  pytest tests/ -q | tail -5
  ```
  期望：基线 103 + 本次新增 17 = 120 passed / 3 failed

- [ ] 保存检查点

---

### Task 9: 手动 smoke test

> 真实启动 Flask 服务在浏览器里看一眼。

- [ ] **Step 9.1：启动前端服务**
  ```bash
  cd /home/chenxinyu/cl/test && source venv/bin/activate
  python -m loop serve
  ```
  默认端口 5500。如果端口被占可加 `--port 8080`。

- [ ] **Step 9.2：浏览器开 `http://localhost:5500/crops`**
  验收：
  - 顶部 `<h1>按 sheet 聚合 · Crops</h1>` 旁边有 `backend: Qwen` 小标签
  - 有 `切到 Claude 视图` 链接
  - 页面正常加载 sheet 卡片（19 个老扁平 sidecar + 1 个新 `output/qwen/1_Illumination.result.json` 都看得到，因为是双源读取）
  - 网络面板（F12）确认请求是 `/api/sheets`

- [ ] **Step 9.3：点击 `切到 Claude 视图` 跳到 `/crops_claude`**
  验收：
  - 顶部 `backend: Claude`
  - `切到 Qwen 视图` 链接（指回 `/crops`）
  - 页面加载 sheet 1（因为 `output/claude/1_Illumination.result.json` 存在）
  - 网络面板确认请求是 `/api/sheets_claude`
  - 其他 sheet 卡片应该没有 sidecar（显示"无 sidecar"或类似），因为 Claude 桶里只有 1 个文件

- [ ] **Step 9.4：访问 `/masked` 和 `/masked_claude`**
  - `/masked`：backend: Qwen，能读到 `image_masked/` 下任何已跑 mask 的图（如果有）
  - `/masked_claude`：backend: Claude，目前 `output/claude/` 没遮挡图的 sidecar，应该显示空或"无 sidecar"

- [ ] **Step 9.5：在 `/crops_claude` 上 hard-refresh（Ctrl+F5）** 确认模板缓存不会让你看错版本

- [ ] **Step 9.6：Ctrl+C 关掉服务，汇报截图或文字描述**

---

## Self-Review（写完后已做一遍，下面是核对结论）

| 自查项 | 结论 |
|---|---|
| Spec 目标 "Claude 独立 3 个 endpoint" | Task 4 实现 + 测试 |
| Spec 目标 "Qwen endpoint 双源 mtime 优先" | Task 3 步骤 3.6-3.8 改成 `[CROPS_RESULT_DIR, CROPS_QWEN_RESULT_DIR]`；Task 3 测试覆盖双源 + mtime collision |
| Spec 目标 "共享模板 + Jinja context" | Task 5 页面路由传 context；Task 6/7 模板用 `{{ ...\|default(...) }}`；Task 8 测试验证 |
| Spec 目标 "Qwen Claude badge 写死" | Task 5 中 `backend_label="Qwen"` / `"Claude"`，纯字符串 |
| Spec 目标 "跨页面切换链接" | Task 5 / 6 / 7 的 `other_page_url`、`other_page_text` |
| Spec 非目标 "不写并排对比视图" | 本计划无涉及 |
| Spec 非目标 "不迁移 19 个老文件" | 双源读取代替物理迁移，老文件原位不动 |
| Spec 非目标 "不动 crops.html 视觉布局" | Task 6 只加 2 行 HTML（badge + 链接），不动 CSS class、不动 table 渲染 JS |
| 既有 187 行 test_frontend.py 不破 | Task 3-8 都跑 `pytest tests/test_frontend.py -q` 监控既有用例 |
| 模板 fetch URL 真实定位 | 已 grep 确认 crops.html 只有 1 处 (`/api/sheets`)，masked.html 1 处 (`/api/masked`)；spec 误写"crops.html 2 处"已在 Key Design Decision #4 修正 |
| `_read_sidecar_for_stem` mtime 边界 | Task 2.4 测试覆盖 `os.utime` 双向 collision |
| Claude endpoint 单源读取 | Task 4.1 测试 `test_api_crops_claude_reads_only_claude_dir` 显式验证不读 flat |
| 占位符 / TBD | 零，所有代码块可直接粘贴 |
| 类型方法签名前后一致 | `_read_sidecar_for_stem(stem, result_dirs)` / `_api_crops_impl(result_dirs)` / `_api_sheets_impl(result_dirs)` / `_api_masked_impl(result_dirs)` —— 4 处签名一致用 `result_dirs: list[Path]` |
| 任务粒度 | 9 个 Task，每个 2-10 步小动作 |
| TDD 红→绿 | Task 2、3、4、8 都先写红测试再实现 |
| 既有 3 红测试 | 全程不修，Task 1 已记录 |

**Inline 修复记录：**
1. 发现 spec 说 "crops.html 替换 2 处 fetch" 与实际代码不符（实际只 1 处），在 Key Design Decision #4 标注、Task 6 按实际 1 处执行。
2. masked.html 没有 `.badge` CSS class（grep 确认），Task 7.3 改用 inline style 兜底，避免引入 CSS class 依赖。
