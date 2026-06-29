# DCU 接线提取 —— 上传 PDF 与 Polarion Index 使用说明

入口脚本：`core/run.py`（在仓库根下执行）。

---

## 0. 环境变量

```bash
# Anthropic / litellm 代理（pipeline 必需）
export ANTHROPIC_AUTH_TOKEN=<litellm key>
export ANTHROPIC_BASE_URL=<litellm base url>

# Polarion index 回填（refresh-index 必需；首次 lookup 自动联网时也需要）
export POLARION_USERNAME=<polarion username>
export POLARION_TOKEN=<polarion PAT>
# 可选：覆盖默认 Polarion 代理与项目 ID
export POLARION_PROXY_URL=<polarion proxy base url>
export POLARION_PROJECT_ID=<polarion project id>
```

---

## 1. Polarion Index 手动刷新

### 何时需要刷新
- Mapping 默认走 **24h TTL 懒加载**：首次 `lookup()` 若 md 过期才联网。
- Polarion 中途改了 `CPM_DeviceIndexAssignment` 想立即生效 → 必须手动刷。

#### 24h TTL 懒加载机制详解

**核心常量**（`mapping/query.py`）
- `_CACHE_MAX_AGE_S = 24 * 3600`（24 小时）
- `_TABLE`：进程内全局变量，缓存解析好的查找表 dict
- `_PARSED_FORMAT_VERSION = 2`：parsed_index.json 的 schema 版本

**`_get_table()` 三级 fallback**（每次 `lookup()` 都走一遍）
1. **进程内命中** — `_TABLE` 非空 → 直接返回，零 I/O
2. **本地 cache 新鲜** — `_md_is_fresh()` 看 md 文件 mtime 距今 < 24h：
   - 优先读 `parsed_index.json`，且 `version` 字段匹配才用
   - 不匹配 / 缺文件 → 重 parse md 并落盘
   - 命中后写回 `_TABLE` 内存
3. **过期或无 cache** — 调 `refresh_cache()` 联网拉新 md → 解析 → 覆写 `parsed_index.json` 和 `_TABLE`

**"懒"在哪**
- 没有 cron、没有 pipeline 启动钩子；TTL 到期不会主动重抓
- 直到下一次 `lookup()` 才触发联网，且只触发一次（拿回来后 `_TABLE` 立刻被填满）
- 同一进程内即使 md 过了 24h，只要 `_TABLE` 已有值（之前调过），也**不会**自动重刷——必须手动 `refresh-index` 或重启进程

**TTL 局限**
- 24h 按本地 md 文件 mtime，**不感知 polarion 服务端版本号**
- Polarion 12h 内改了表，本地 24h 内不会重抓，业务侧拿的还是旧值
- 解决：手动 `python -m dcu_wiring_extract.run refresh-index`

### 命令
```bash
# 方式一：通过 run.py 入口（推荐）
python -m dcu_wiring_extract.run refresh-index

# 方式二：直接调 mapping 子包（等价）
python -m dcu_wiring_extract.mapping refresh
```

### Python 调用
```python
from dcu_wiring_extract.run import refresh_polarion_index
n_rows = refresh_polarion_index()      # 强制重抓，返回解析后的条目数
```

### 刷新流程（一句话版）
代理（`POLARION_PROXY_URL`）→ login → list documents → download zip → 解 md → 解析成 `(ecu, connector, pin) → [(iface, index, device_class), ...]` → 覆写 `parsed_index.json`。

### Cache 落盘位置
```
dcu_wiring_extract/mapping/.cache/
├── session.json                                  # polarion 登录 token + 过期时间
├── polarion_devindex.zip                         # 原始 zip 备份
├── CPM_DeviceIndexAssignment/
│   └── CPM_DeviceIndexAssignment.md              # 原始 markdown
└── parsed_index.json                             # 解析后的查找表（带 version 字段）
```

### 注意点
- 全量覆盖，无增量；24h TTL 是按 md 文件 mtime 判断的，不感知 polarion 服务端版本号。
- HTTP 错误统一抛 `PolarionError`，无自动重试；session 失效仅按过期时间判断，无 401 重登逻辑。

---

## 2. 上传单张 PDF —— 路径约定

每次 `single` 上传会自动分配一个 `<idx>_<时间戳>` slug：

```
dcu_wiring_extract/
├── pdf/uploads/<idx>_<YYYYMMDD_HHMMSS>/
│   └── <原文件名>.pdf                            # 上传时 shutil.copy2 拷进来
└── out/uploads/<idx>_<YYYYMMDD_HHMMSS>/         # ← 与 pdf 同名 slug
    ├── <pdf_stem>.json                          # 最终结果
    ├── artifacts/<pdf_stem>/                    # L1 裁图等中间产物
    ├── probe_cache/<pdf_stem>/                  # L0 probe 缓存
    └── trace/                                   # L4 trace JSON
```

> 内部结构与 batch run（如 `out/run_20260622_080453_reliab32/`）一致。

**idx 分配规则**：扫 `pdf/uploads/` 和 `out/uploads/` 已存在子目录最大编号 +1，双端取 max 防撞号。

---

## 3. 上传单张 PDF —— 使用方式

### 命令行
```bash
python -m dcu_wiring_extract.run single <pdf 路径>

# 示例
python -m core.run single \
    data/inputs/pdf/gt/<your-pdf>.pdf

# 可选参数
#   --out <dir>      覆盖默认输出目录（不再自动建 slug，直接写到这里）
#   --png-dir <dir>  覆盖 PNG 缓存目录（默认 pdf/png/）
#   --force          slug 下 JSON 已存在也强制重跑
```

### Python 调用
```python
from dcu_wiring_extract.run import extract_pdf

out_json = extract_pdf(
    pdf_path="/path/to/Foo.pdf",   # 必填
    # out_dir=None,                # 不传 → 走 slug 自动分配
    # png_dir=None,                # 不传 → 默认 pdf/png/，缺 PNG 自动 fitz zoom=3 渲染
    # force=False,
)
# out_json 是写好的 JSON 绝对路径
# 副作用：在 pdf/uploads/ 和 out/uploads/ 下生成同名 slug 子目录
```

### 输出示例
```
[upload] slug=12_20260623_141532
[upload] pdf  → <repo-root>/data/inputs/pdf/uploads/12_20260623_141532/Foo.pdf
[upload] out  → <repo-root>/data/outputs/out/uploads/12_20260623_141532
[render] PNG 不存在，渲染 Foo.png (zoom=3.0)
[done] Foo.pdf  pins=42  87.3s
[json] <repo-root>/data/outputs/out/uploads/12_20260623_141532/Foo.json
```

---

## 4. 批量跑（参考）

```bash
python -m dcu_wiring_extract.run all \
    [--pdf-dir <目录>]      # 默认 pdf/gt/
    [--out <目录>]          # 默认 out/run_<时间戳>/
    [--concurrency N]       # 默认 3
    [--force]
```

批量模式输出根为 `out/run_<YYYYMMDD_HHMMSS>/`，**不走** `out/uploads/` 的 slug 体系。

---

## 5. L3 触发条件（pipeline 走深逻辑）

Pipeline 单 pin 流程：`L0 probe → L1 BFS+Opus → L2 规则评估 → L3 loop?(条件触发) → L4 落盘`。

L3 走的是 Opus 多轮工具调用回退路径，**只有 L2 触发了至少一条规则才会进 L3**；否则 verdict 直接由 L1 结果生成（`_verdict_from_l1`）。

### 触发判定（`pipeline/l2_engine.py`）
```python
triggered, escalate = evaluate(l1)   # 跑完 RULES_REGISTRY 里所有规则
if escalate:
    verdict = run_l3(task, l1, triggered, pctx)
```
`escalate = bool(triggered)`——**任一规则命中即升 L3**，规则间是 OR 关系。

### 当前规则集（`pipeline/rules/`）

| 规则 ID | 触发条件 | 业务含义 |
|---|---|---|
| `R1_bfs_dead` | `l1.start_degree == 0` **或** `l1.endpoint.kind == "none"` | BFS 起点孤立，或一路追下去根本没找到端点；线索全断 |
| `R1b_endpoint_not_pin` | `l1.endpoint.kind == "dead_end"` | BFS 终止在非 pin 叶子（多半钻进了器件内部符号），需要 Opus 二判 |
| `R2_endpoint_contains_xcode` | `l1.device_type` 匹配正则 `X\d{3}` | L1 给出的 device_type 含 X 代号——疑似把连接器编号当器件名回显，需要 L3 纠正 |

### 不触发 L3 的情况
- L1 BFS 顺利走到 pin 端点（`endpoint.kind in {"pin", ...}`）且 `start_degree > 0`
- `device_type` 干净（无 X 代号回显）

此时直接 `_verdict_from_l1(l1)`，L3 跳过，效率最高。

### 触发后产物
- `pctx._l3_turns`：L3 多轮对话的完整 turn 列表（写进 trace JSON）
- 最终 `verdict` 由 L3 的工具调用结果生成，覆盖 L1 的初判

---

## 6. 常见组合操作

```bash
# 1) Polarion 表刚改完 → 重刷 index → 立刻跑一张新 PDF
python -m dcu_wiring_extract.run refresh-index
python -m dcu_wiring_extract.run single /path/to/new.pdf

# 2) 已上传过的 slug 想重跑（覆盖结果）
python -m dcu_wiring_extract.run single /path/to/new.pdf --force

# 3) 不想用 slug 体系，直接指定输出
python -m dcu_wiring_extract.run single /path/to/new.pdf --out ./my_out/
```
