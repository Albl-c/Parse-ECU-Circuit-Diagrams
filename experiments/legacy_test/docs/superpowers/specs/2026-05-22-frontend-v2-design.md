# Frontend v2 — 设计文档

> 状态:已确认(brainstorm 直通实施,跳过单独评审)
> 上游 spec:`docs/superpowers/specs/2026-05-22-prompt-refinement-loop-design.md`
> 基线代码:`frontend/app.py`、`frontend/templates/index.html`、`frontend/static/{app.js, style.css}`、`loop/run.py`、`refiner/refine.py`

---

## 1. 范围与目标

**做什么**:在现有 `frontend/` 骨架基础上,补足三件事:
1. Prompt 浏览(点 sidebar 版本号在主区切 `[Prompt]` tab,显示 prompt 全文 + 改进点)
2. Refiner 草稿编辑 + 新版本创建 + 测试触发(从浏览器直接走完闭环,不必切回命令行)
3. 后台测试进度状态条(非阻塞,3 秒轮询)
   附带:Eval tab 内 image-card 布局从三栏改成上下;图片支持 lightbox 缩放;diff 三色加中文图例。

**为什么**:闭环现在到 `loop serve` 只能消费 eval,无法在前端完成 prompt 迭代。每改一版要切到命令行 `loop round`,体验断裂、操作链长。

**不做**:
- 不引入 React/Vue 等前端框架(继续 vanilla JS + Jinja2)
- 不改 scorer/refiner/loader 内部算法
- 不做 prompt A/B 路由、不做多用户/认证
- 不做实时日志流(SSE) —— 状态条够用
- 不并发跑 run(同一时刻一个,锁机制)

---

## 2. 总体架构

改 3 个模块 + 加 1 个状态文件 + 1 个锁文件:

| 模块 | 改动类型 |
|---|---|
| `frontend/app.py` | 加 4 个新路由 |
| `frontend/templates/index.html` | tab 容器、状态条、lightbox 容器 |
| `frontend/static/app.js` | tab 切换、image-card 布局改、lightbox、状态条轮询、Prompt tab 表单 |
| `frontend/static/style.css` | tab 样式、状态条样式、lightbox 样式、上下布局 grid |
| `loop/run.py` | 每张图前/后写 `status.json`;运行结束删锁 |
| `loop/__main__.py`(或 `loop/run.py`) | `loop round` 链改成 `run → score → refine` |
| `refiner/refine.py` | 输出加 `changes:` 列表块(供前端解析进 meta.yaml) |
| **新增**`result/.running` | 全局锁文件,内容 = `<version>/<run_id>` |
| **新增**`result/<v>/<run>/status.json` | 当前 run 的进度状态 |

无新增 Python 模块。

---

## 3. UI 布局

```
┌─ Sidebar ───────┬─ Main ──────────────────────────────────────────┐
│ Runs            │ ┌─ 顶部状态条(测试中才显示)──────────────┐ │
│ ▾ v2 (3 runs)   │ │ ⏳ v3 测试中 │ 2/5 │ image_3 │ 4m12s    │ │
│   ○ 20260522_05 │ └──────────────────────────────────────────────┘ │
│   ● 20260522_06 │                                                 │
│ ▸ v1 (1 run)    │ [Prompt]  [Eval]   ← tab 切换                  │
│                 │ ────────────────────────────────────────────── │
│                 │ (内容区 —— §4 Prompt tab / §5 Eval tab)        │
└─────────────────┴─────────────────────────────────────────────────┘
```

**Sidebar 交互变化**:
- 现在:点 run → 加载 eval
- 改后:点**版本号** → 主区切 `[Prompt]` tab + 加载该版本 prompt;点 **run** → 主区切 `[Eval]` tab + 加载 eval
- 当前激活的版本/run 用 `.active` 高亮(沿用现状)

**Tab 状态由 JS 管理**,默认进入应用展示空 Eval(`选择一个 run 查看`);点版本切到 Prompt;点 run 切到 Eval。

---

## 4. Prompt tab(新)

布局(自上而下):

```
┌─ [Prompt]  [Eval] ───────────────────────────────────────────┐
│ === v2 (base: v1) ========================================== │
│ 改进点 (meta.yaml.changes):                                    │
│   • device_type 替换 connected_device                         │
│   • Connector 形如 X304_7_8(含针号)                          │
│                                                                │
│ Prompt 全文 (只读):                                            │
│ ┌───────────────────────────────────────────────────────────┐ │
│ │【任务】你是 ECU 接线图分析专家……                          │ │
│ └───────────────────────────────────────────────────────────┘ │
│                                                                │
│ === 最新 run 的 Refiner 草稿 (20260522_06) ================= │
│ ┌───────────────────────────────────────────────────────────┐ │
│ │【任务】你是 ECU 接线图分析专家……                          │ │
│ │(textarea,可编辑)                                          │ │
│ └───────────────────────────────────────────────────────────┘ │
│                                                                │
│ === 创建新版本 ============================================== │
│ 版本号:  [v3____]   图片范围: [1-5____]                       │
│ Changes (refiner 已填,可改):                                  │
│   ┌────────────────────────────────────────────────────────┐ │
│   │ - 强化 connector 针号无法识别时的处理                  │ │
│   │ - 加注 ECU 名前缀大小写                                │ │
│   └────────────────────────────────────────────────────────┘ │
│ [创建并测试]                                                   │
└────────────────────────────────────────────────────────────────┘
```

**字段来源**:
- 当前版本号:沿用 sidebar 选中状态
- 改进点 / Prompt 全文:`GET /api/prompt/<version>` → 读 `prompts/<v>/{prompt.md, meta.yaml}`
- 最新草稿:`GET /api/draft/<version>` → 该版本最新 run 的 `result/<v>/<latest>/refiner_draft.md`(无则提示"无草稿")
- Changes(创建表单内):从草稿头部解析(refiner 输出格式见 §8)

**[创建并测试] 行为**:
1. 前端校验:版本号符合 `^v[0-9]+$`、未占用、图片范围为 `N` 或 `N-M`(N≤M,均在 1..11)
2. POST `/api/run` body:`{version, prompt_text, changes, image_range, base_version}`
   - `changes`:**前端把 textarea 按行 split**,去掉空白行 + 去 `- ` 前缀,传 JSON array(如 `["强化 ...", "加注 ..."]`)
3. 后端检查 `result/.running` 锁 → 失败 409
4. 后端写 `prompts/<新版本>/prompt.md`(用户编辑后的 prompt_text)+ `prompts/<新版本>/meta.yaml`(模板见 §10.2)
5. 起 subprocess `python -m loop round --prompt <新版本> --only <range>`,立即返回 `{run_id}`
6. 前端切到 `[Eval]` tab,顶部状态条出现,轮询 `/api/status`

**版本号未占用校验**:`prompts/<v>/` 目录不存在 → 通过;存在 → 报错,要求换号。

---

## 5. Eval tab(改现有 image-card)

布局从原三列(image | predicted | gt)改为上下:

```
┌─ image_1.png  F1 0.87 · P 0.90 · R 0.85 · 35/4/6 ─────────────┐
│ ┌────────────────────────────────────────────┐                │
│ │            [图片](点击放大)                │                │
│ │   (max-width: 100%, 跟随卡片宽度)          │                │
│ └────────────────────────────────────────────┘                │
│                                                                │
│ 图例: 🟩 正确(TP)  🟥 多预测(FP)  ⬜ 遗漏(FN)               │
│                                                                │
│ ┌─── Predicted ────────────┐  ┌─── Ground Truth ──────────┐  │
│ │ DCU Heater X304_7_8 🟩   │  │ DCU Heater X304_7_8 🟩   │  │
│ │ DCU Door   X309     🟥   │  │ DCU Door L X309     ⬜   │  │
│ └──────────────────────────┘  └──────────────────────────┘  │
│                                                                │
│ ▸ notes (折叠)                                                 │
└────────────────────────────────────────────────────────────────┘
```

**变化点**:
1. `.image-card.open .image-card-body` 从 `grid-template-columns: 280px 1fr 1fr` 改为 `display: flex; flex-direction: column; gap: 12px;`
2. 图片下方加图例行:`<div class="legend">🟩 正确(TP) · 🟥 多预测(FP) · ⬜ 遗漏(FN)</div>`
3. 两表保留并排(在图片下方一个 grid 里,2 列等宽)
4. 点图触发 lightbox(见 §6)
5. 沿用现有 TP/FP/FN 三色逻辑,无算法变化

---

## 6. 图片 Lightbox

原生 HTML/CSS/JS,不引入 lib:
- 容器:`<div id="lightbox" hidden>` 全屏覆盖,半透明黑底
- 内部:`<img>` 居中,初始 `transform: scale(1) translate(0,0)`
- 交互:
  - 鼠标滚轮 → `scale` 在 0.5 ~ 5 之间调
  - 鼠标拖动 → `translate` 跟随
  - ESC / 点黑底 / 点右上 [×] → 关闭
- 状态(scale + translate)保存在 JS 闭包,关闭后重置

---

## 7. 顶部状态条

仅在 `/api/status` 的 `state == "running"` 时显示。HTML:

```html
<div id="status-bar" class="status-bar" hidden>
  <span class="status-icon">⏳</span>
  <span class="status-label">v3 测试中</span>
  <span class="status-progress">2/5 完成</span>
  <span class="status-current">当前 image_3.png</span>
  <span class="status-elapsed">4m12s</span>
</div>
```

JS:
- 应用启动 + 每 3 秒(`setInterval`)拉一次 `/api/status`
- `state == "running"` → 显示 + 更新文本
- `state == "done"` → 隐藏状态条 + 自动刷一次 `/api/runs`(让 sidebar 出现新 run),弹出非阻塞 toast `✅ v3 测试完成`
- `state == "error"` → 状态条变红,显示 `❌ {error_message}`,加 [清理] 按钮(POST `/api/cleanup` 删锁删 status 的 error 标记)
- `state == "idle"` → 隐藏

轮询独立于其他操作,用户切 tab/点 run 不影响。

---

## 8. 数据契约

### 8.1 `result/<v>/<run>/status.json`

```json
{
  "version": "v3",
  "run_id": "20260524_103000",
  "state": "running",
  "image_range": "1-5",
  "images": [
    {"name": "1_xxx.png", "state": "done",    "elapsed": 312.7, "f1": 0.84},
    {"name": "2_xxx.png", "state": "running", "started_at": 1234567890}
  ],
  "done": 1,
  "total": 5,
  "current": "2_xxx.png",
  "started_at": 1234567000,
  "error": null
}
```

字段:
- `state`: `"running" | "done" | "error"`
- `done / total`: 整数;`done` 不区分成功/失败,仅计完成数(详情看 `images[].state`)
- `current`: 当前正在跑的图名,`state != "running"` 时可为 null
- `images[].state`: `"pending" | "running" | "done" | "error"`
- `images[].elapsed / f1`: 仅 done 时有
- `error`: 顶层级错误(如启动失败、子进程崩溃);单图失败仅写 `images[i].error`,不影响 state

### 8.2 `result/.running`(锁文件)

纯文本一行:`<version>/<run_id>` 例如 `v3/20260524_103000`。

`status.json` 路径即:`result/{内容}/status.json`。

### 8.3 `refiner/refine.py` 输出格式

`refiner_draft.md` 头部加 YAML front-matter:

```markdown
---
base: v2
changes:
  - "强化 connector 针号无法识别时的处理"
  - "加注 ECU 名前缀大小写"
---
【任务】你是 ECU 接线图分析专家……
(prompt 正文)
```

前端 `/api/draft` 解析这块 front-matter,把 `changes` 列表回填到创建表单。

### 8.4 `prompts/<新版本>/meta.yaml` 模板

```yaml
name: v3
date: "2026-05-24"
base: v2
author: "frontend"
notes: ""
changes:
  - "强化 connector 针号无法识别时的处理"
  - "加注 ECU 名前缀大小写"
output_schema:        # 直接复制 base 版本的
  ecu_type: ECU_Type
  interface: Interface
  device_type: Device_Type
  connector: Connector
  index: Index
normalize:            # 直接复制 base 版本的
  trim: true
  collapse_ws: true
  strip_parens: false
  case_insensitive: true
```

`output_schema` / `normalize` 字段从 base 版本继承(读 `prompts/<base>/meta.yaml`)。

---

## 9. 后端 API

### 9.1 已有(不动)

```
GET  /                         # index.html
GET  /api/runs                 # [{"version", "runs": [...]}]
GET  /api/eval/<v>/<run>       # eval.json 原文
GET  /img/<path:filename>      # 静态发图
```

### 9.2 新增

```
GET  /api/prompt/<version>
  → 200 {"prompt_md": "...", "meta": {...解析后的 yaml...}}
  → 404 版本不存在

GET  /api/draft/<version>
  → 200 {"draft_md": "...", "changes": [...], "run_id": "..."}
       (该版本最新 run 的 refiner_draft.md)
  → 404 无草稿

POST /api/run
  body: {
    "version": "v3",
    "prompt_text": "...",
    "changes": ["...", "..."],
    "image_range": "1-5",
    "base_version": "v2"
  }
  → 201 {"run_id": "20260524_103000"}
  → 400 {"error": "版本号格式错"} 等校验失败
  → 409 {"error": "已有 run 在跑", "running": "v2/20260524_102000"}

GET  /api/status
  → {"state": "idle"}  或  status.json 全文(state running/done/error)

POST /api/cleanup
  → 200 {"cleaned": true}  删 .running 锁 + 重置 error
  → 400 {"error": "当前无 error 状态"}
```

**安全约束**:
- 版本号 / run_id 必须 match `^[a-zA-Z0-9_]+$`,杜绝路径穿越(沿用现有 abort(400) 模式)
- `prompt_text` 写入前不做内容审查(用户已可任意写 prompts/ 目录)
- `image_range` 解析后越界(>11 或 <1)→ 400

---

## 10. loop / refiner 改动

### 10.1 `loop/run.py`

入口加 `status.json` 写入,核心逻辑:

```python
def run(prompt_version: str, image_range: str | None = None):
    images = _resolve_images(image_range)  # 已存在或新加
    status_path = _status_path(prompt_version, run_id)
    lock_path = Path("result/.running")

    # 1. 抢锁
    try:
        fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, f"{prompt_version}/{run_id}".encode())
        os.close(fd)
    except FileExistsError:
        raise RuntimeError(f"已有 run 在跑: {lock_path.read_text()}")

    try:
        _write_status(status_path, state="running", images=images, ...)
        for i, img in enumerate(images):
            _update_image(status_path, i, state="running")
            result = run_one(img, prompt_version)
            _update_image(status_path, i, state="done", elapsed=..., f1=None)
        _write_status(status_path, state="done")
    except Exception as e:
        _write_status(status_path, state="error", error=str(e))
        raise
    finally:
        lock_path.unlink(missing_ok=True)
```

f1 在 score 阶段才有,这里先空着;score 完成后再回填(`scorer/score.py` 写 eval.json 时顺手更新 status.json 的 `images[i].f1`,可选,不强制)。

### 10.2 `loop round` 链

伪代码:

```python
def cmd_round(args):
    run_id = _ts()
    cmd_run(args.prompt, args.only, run_id)       # 写 raw.json + status.json
    cmd_score(args.prompt, run_id)                # 写 eval.json
    cmd_refine(args.prompt, run_id)               # 写 refiner_draft.md(可失败不阻塞)
```

`refine` 失败(API 报错等)→ status.json 顶层加 `refine_error: "<msg>"` 字段,但 `state = "done"`(主流程视为成功,前端状态条显示"完成 ⚠ refine 失败")。`images[].error` 仅用于单图 runner 失败,不复用给 refine。

### 10.3 `refiner/refine.py`

输出 markdown 时,头部加 front-matter:

```python
# draft_path = result/<v>/<run>/refiner_draft.md
front_matter = f"---\nbase: {base_version}\nchanges:\n" + "".join(
    f'  - "{c}"\n' for c in changes_list
) + "---\n"
draft_path.write_text(front_matter + body, encoding="utf-8")
```

`changes_list` 由 Claude 在生成草稿时一并产出(prompt 模板加一段:"在 prompt 开头先列出本次相对 base 的 3-5 条改进点")。如果 refiner 没产出 changes(老版本),前端解析时 `changes = []`,创建表单的 textarea 为空,用户手填。

---

## 11. 错误处理与崩溃恢复

- **Subprocess 崩溃**:`finally` 删锁兜底;若没兜住(SIGKILL),Flask 启动时检测:
  - `result/.running` 存在 → 读里面路径 → 检查 status.json 的 `started_at` 是否超过阈值(例如 1 小时无更新)→ 删锁 + 写 `error: "进程崩溃,已清理"`
- **API 失败**(单图 timeout):runner 现有行为照旧,status 写 `images[i].state = "error"`,主 run 继续下一张
- **磁盘满**:写 status.json 失败 → log 报警,后续读 status 时返回 idle(状态条不显示),用户感知为"测试静默挂了" —— 接受这个降级
- **前端轮询 5xx**:状态条变灰显示 `⚠ 状态未知`,继续重试,不阻断用户

---

## 12. 文件清单(汇总)

| 文件 | 类型 |
|---|---|
| `frontend/app.py` | 改:+4 路由 |
| `frontend/templates/index.html` | 改:加 tab、状态条、lightbox 容器 |
| `frontend/static/app.js` | 改:tab/状态条/lightbox/Prompt tab 表单 |
| `frontend/static/style.css` | 改:tab/状态条/lightbox/上下布局 |
| `loop/run.py` | 改:status.json + 锁 |
| `loop/__main__.py`(或 run.py) | 改:`loop round` 串联 refine |
| `refiner/refine.py` | 改:输出加 front-matter |
| `result/.running` | 运行时生成,gitignore |
| `result/<v>/<run>/status.json` | 运行时生成,gitignore |

`.gitignore` 加一行:`result/.running`(status.json 在 result/<v>/ 下已被 gitignore 覆盖,假设当前已忽略 result/)。

---

## 13. 验收清单(沿用 D7,全手测)

1. **§5 Eval 上下布局 + 图例**:`python frontend/app.py` → 浏览器 → 点任意 run → image-card 展开后看到图在上、图例 + 两表在下、TP/FP/FN 三色 + 中文标注
2. **§6 Lightbox**:点图 → 全屏弹出 → 滚轮缩放、拖动平移、ESC 关闭
3. **§3 Sidebar 切 tab**:点版本号 → 主区切 Prompt tab,显示 prompt 全文 + 改进点;点 run → 主区切回 Eval
4. **§4 Prompt tab 显示**:有 refiner_draft.md 的版本 → 草稿区有内容,无草稿 → 显示 "无草稿"
5. **§4 创建新版本**:在 v2 的 Prompt tab 改草稿 → 输入 `v3` + `1-2` → [创建并测试]
   - 验证 `prompts/v3/{prompt.md, meta.yaml}` 已生成,meta.yaml 含 base/changes/output_schema
   - 验证主区切到 Eval tab,顶部状态条出现 `⏳ v3 测试中 0/2`
6. **§7 状态条轮询**:等 1-2 张图跑完(单图 3 分钟左右),状态条更新 `1/2 完成`,done 后状态条消失 + sidebar 出现 v3
7. **§7 并发拒绝**:测试跑到一半,再次提交一次创建 → 应该 409
8. **§11 崩溃恢复**:测试跑到一半,`pkill -9 -f "loop round"` → 重启 Flask → 应清理锁、状态条显示 error
9. **v1 链路不影响**:`python main.py --stage analyze` 仍正常,旧 `result/results_*.json` 路径不被新逻辑触碰

---

## 14. 已显式决议(对应 brainstorm 7 轮)

| ID | 决议 |
|---|---|
| F1 | "单位" = 一张图,沿用 image-card 折叠 |
| F2 | 三色保留 + 中文图例 |
| F3 | Sidebar 精简,主区双 tab `[Prompt] [Eval]` |
| F4 | Refiner 自动触发(loop round 链) |
| F5 | 创建表单:用户**手动输入**版本号 + 图片范围 |
| F6 | 测试**异步**,顶部状态条轮询 |
| F7 | 后台调度走方案 A(状态文件 + 锁,无 SSE) |

---

## 15. 风险

- **R1**:`loop/run.py` 改动渗入 status.json 写入,跟 `l2_tester.runner` 内部循环耦合 —— 需要确认是否动 runner 还是只在 loop wrapper 层做。建议:只在 `loop/run.py` 的循环外层写,**不动 runner**。每张图开始/结束都在 wrapper 控制范围内。
- **R2**:`refiner/refine.py` 输出格式变化(加 front-matter)→ 旧 `refiner_draft.md` 无 front-matter,前端解析得做兼容(无 front-matter → `changes=[]`,直接展示全文)。
- **R3**:lightbox 拖动 + 缩放原生实现,需注意 touch 设备暂不支持(只测桌面)
- **R4**:`POST /api/run` 写 prompts/ 目录会污染版本控制 —— 用户应自己 git add 新版本目录;前端不自动 commit
- **R5**:`loop round` 串联 refine 后,refine API key 必须配置好,否则每次 round 都报错;refine 失败不应让 round 失败(§10.2 已说明降级)

---

## 16. 总改动量预估

- 后端:~150 行(`app.py` 4 个路由 + `loop/run.py` status 写入)
- 前端 JS:~250 行(tab 管理 + Prompt tab 渲染 + 状态条轮询 + lightbox + 表单提交)
- 前端 CSS:~80 行(tab / 状态条 / lightbox / 布局调整)
- HTML:~30 行新增 markup
- `refiner/refine.py`:~10 行(front-matter 生成)
- 总:~520 行(净增,不算测试 —— 按 D7 无测试)
