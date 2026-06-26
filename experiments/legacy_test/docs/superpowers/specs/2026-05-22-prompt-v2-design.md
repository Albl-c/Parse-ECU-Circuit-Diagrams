# Prompt v2 — 设计文档

> 状态：待用户审阅
> 上游：`prompts/v1/prompt.md`
> 与早期 spec 的关系：`docs/superpowers/specs/2026-05-19-evaluator-design.md` 第 3、4、6 节也规划过一个 `prompts/v2/`(目标是配合 evaluator 用大写列名 + Index 留空)。该 v2 **从未实现**(目录不存在)。本 spec 抢占 v2 名字,设计完全不同 —— 4 列 schema、`X304_7_8` 合并连接器/针号。若后续仍需 evaluator 链路,需另起 `v3` 或在 evaluator 适配本 v2 的 schema。

---

## 1. 范围与目标

**做什么**:在 v1 基础上重做 prompt,让模型识别 ECU 上非 D_bus 引脚 + 与之相连的外设,**按"一外设一行"输出**,并把连接器号 + 针号合并成单字段。

**为什么**(基于 `result/time3/results_v1_*.json` 5 张图的实测):

- v1 输出行粒度不稳定 —— test2 输出 72 行(逐针),test5 仅 5 行(整组聚合如 `Heater *2`)
- v1 经常把多个外设逗号拼进同一行的 `connected_device`(test1: 6 个灯塞一行)
- v1 的 `index` 字段频繁是 `N/A` 或 `ALL`(test4 全为 N/A, test5 全为 ALL),独立字段没起到作用
- v1 的 Interface 粒度模糊 —— 有时是引脚信号名(`LED+`、`12V`),有时是类别(`Illumination`、`Heater`)

**不做什么**:

- 不动 v1 任何文件(v1 链路保持可跑)
- 不动 ground_truth / evaluator(那是另一条线)
- 不改 API 客户端、不改 runner 主流程

---

## 2. Schema(v2 JSON 输出)

模型仍输出 JSON(沿用现有 analyzer/runner 管线)。字段如下:

```json
{
  "interfaces": [
    {
      "ecu_type": "DCU",
      "interface": "Heater",
      "device_type": "Hygiene icon light(12V)",
      "connector": "X304_7_8",
      "index": ""
    }
  ],
  "total_interfaces": 1,
  "notes": "可选补充说明"
}
```

| JSON 字段 | MD 表头 | 含义 |
|----------|--------|------|
| `ecu_type` | ECU Type | ECU 名称(DCU / BCM / VCU / HEU CM …) |
| `interface` | Interface | ECU 侧标的功能**类别**名(Heater / Illumination / Step motor / Door switch …)。**禁止**带 `*n` 后缀(`Heater *2` 是错的,应只写 `Heater`) |
| `device_type` | Device Type | 图中实际画出的外设名,可在末尾用括号附带**图中标注的任何相关信息**(电气规格、位置/朝向、型号、颜色、备注等),如 `Hygiene icon light(12V)`、`RC top light secondary light (350mA, 2W)`、`Door switch (Left front)`。多项信息用逗号分隔放进同一对括号 |
| `connector` | Connector | `X<连接器号>_<针1>_<针2>...`;针号必须来自图中标注(从图中标的 1 开始往后数),读不出针号就只写 `X304`,**禁止**自编 `_?_?` 或顺序编号 |
| `index` | (不渲染) | **v2 阶段始终留空字符串 `""`**。不是从图中识别的信息,字段保留以便后续(如真值对齐、外部编号)填充。MD 表不展示此列 |

**相比 v1 的字段变化**:

| v1 | v2 | 说明 |
|----|----|------|
| `ecu_type` | `ecu_type` | 不变 |
| `interface` | `interface` | 不变名字,但语义聚焦到功能名(Heater),不要写到引脚信号位(LED+) |
| `connected_device` | `device_type` | 重命名;括号可加图中标注的任何相关信息(电气、位置、型号、颜色…) |
| `connector` | `connector` | 不变名字,但格式从 `X304` 改为 `X304_7_8` 形式(针号并入) |
| `index` | `index` | 保留字段,但 **v2 始终留空字符串 `""`**;不是从图中识别的信息 |

---

## 3. 行规则

**只输出"有外设连接"的非 D_bus 接口**:

- 没画出外设的引脚 **直接忽略**,不出行
- `device_type` 在 v2 输出里**永远不应为 N/A**(N/A 行 = 校验失败)

**一外设(一引脚组)一行**:

- X304 上接 4 个灯就出 4 行,各自带自己针号:`X304_1_2`、`X304_3_4`、`X304_5_6`、`X304_7_8`
- **禁止**把多个外设逗号/分号拼进 `device_type`(v1 test1 反面教材)
- **禁止** `*4` / `ALL` 这类聚合写法(v1 test5 反面教材)
- Device Type 里的分号只能出现在示例文档中作分隔示例,模型输出的单个 cell 内不应出现分号

**Connector 拼接规则**:

- 针号必须来自图中的标注数字 —— 图中针 1 起算,2、3、4 顺次。**禁止** 模型自己重新编号
- 针号按数值升序拼接:`X304_7_8`,不是 `X304_8_7`
- 单针设备:`X304_7`
- 针号无法识别时:只留 `X304`,**禁止** `X304_?_?` 这种伪针号
- 字母针号:`X304_A1_A2` 也合法(原样保留图中标记)

**排序规则**(让同类相邻):

- 一级排序:`ecu_type` 升序
- 二级排序:`interface` 字典序(同类 Interface 行相邻,如所有 Heater 行连在一起)
- 三级排序:`connector` 字典序

---

## 4. 反幻觉约束(继承 v1 并强化)

- ECU 侧 Interface 名字 ≠ 外设。看到 `Step motor` 不能编出一个 `Step motor` 设备 —— 必须图中真画了对端器件才填 `device_type`
- D_bus / DBUS / d_bus 接口跳过
- 没有外设连接的引脚整行**省略**,不出 N/A 行(参见第 3 节)
- 括号里的附加信息(电气规格、位置、型号、颜色等)只在图中明确标注时添加,不猜
- 针号只从图中标注读,读不出就只留连接器号,不要猜数字
- `index` 字段一律输出空字符串 `""`,**禁止**模型自行编号填入

---

## 5. 下游代码改动

### 5.1 `prompts/v2/`(新增)

- `prompts/v2/prompt.md`:本 spec 第 2-4 节翻译成中文 prompt
- `prompts/v2/meta.yaml`:`base: v1`,`changes:` 列出 4 个字段变更和 4 个行规则强化

### 5.2 `l2_tester/analyzer.py`(改)

`_validate_json_structure` 当前硬编码 v1 字段集 `['ecu_type', 'interface', 'connected_device', 'connector', 'index']`(analyzer.py:80)。

改动:函数签名加 `prompt_version: str` 参数,内部按版本选字段集:

```python
REQUIRED_FIELDS_BY_VERSION = {
    'v1': ['ecu_type', 'interface', 'connected_device', 'connector', 'index'],
    'v2': ['ecu_type', 'interface', 'device_type', 'connector', 'index'],
}
```

v1 路径保持完全不变,只在 v2 时走新字段集(注意 v2 仍含 `index`,但语义是"始终空字符串")。`test_image` / `analyze` 调用链顺着把版本号传下去(runner 已知道 `--prompt` 参数,顺势透传)。

**v2 额外结构校验**(在字段存在性校验之上):

- 若某行 `device_type == "N/A"`(或空、None)→ 校验失败,理由"v2 不允许 N/A 设备行"
- 若 `interface` 含 `*` 或 `ALL` 字样 → 校验失败,理由"Interface 不应带聚合后缀"
- 若 `device_type` 含 `;` 分号 → 校验失败,理由"单 cell 不应拼多个设备"
- 若 `index` 非空字符串 → 校验失败,理由"v2 阶段 index 应留空"

### 5.3 `analysis/json_to_md.py`(新增)

输入:`result/results_v2_*.json`(runner 产物,与 v1 结构相同的 list-of-dict);
输出:`result/results_v2_*.md`(同名换扩展名)。

每张图先写一个 H2 标题(图名 + success 标记),然后输出 4 列 markdown 表(`ECU Type | Interface | Device Type | Connector` —— **不渲染 index 列**),行来自该图 `parsed_data.interfaces`。失败的图(`overall_success=false`)只写标题 + 错误信息,不出表。

格式与现有 `result/time3/to_md.py` 思路一致(查看后参考样式即可),但列数改为 4 列。

### 5.4 `analysis/json_to_dsv.py`(改)

当前硬编码 v1 字段集(json_to_dsv.py:139-141 读 `connected_device`)。同样按 prompt_version 切换字段读取逻辑;v2 路径里 `device_type` 写到 DSV 的 `connected_device` 列,`index` 列直接取 v2 的空字符串(DSV 行结构对外不变,保兼容)。

具体策略:在 `process_one_result` 入口处探测 `parsed_data.interfaces[0]` 含 `device_type` 还是 `connected_device`,选对应读取分支。**不**改 DSV 输出列定义。

### 5.5 `main.py`(改)

`stage_analyze` 现调用三个分析模块。新增第四步:`json_to_md`。无版本判断 —— `json_to_md` 内部按字段探测决定是否输出(v1 结果会被跳过或退化输出)。

---

## 6. 改动清单(汇总)

| 文件 | 类型 |
|------|------|
| `prompts/v2/prompt.md` | 新增 |
| `prompts/v2/meta.yaml` | 新增 |
| `l2_tester/analyzer.py` | 改:字段集按版本切换 |
| `analysis/json_to_md.py` | 新增 |
| `analysis/json_to_dsv.py` | 改:按字段名探测兼容 v1/v2 |
| `main.py` | 改:`stage_analyze` 加 json_to_md |

---

## 7. 验收

1. `python -m l2_tester.runner --prompt v2`(对 archived/ 全量或单张 test1.png)能跑通,`overall_success=true`,parsed 结构含全部 5 字段,且每行 `index == ""`
2. `python -m analysis.json_to_md result/results_v2_*.json` 生成的 .md 表与样例行格式一致:
   ```
   | ECU Type | Interface | Device Type             | Connector |
   | DCU      | Heater    | Hygiene icon light(12V) | X304_7_8  |
   ```
3. v1 链路不受影响:`python -m l2_tester.runner --prompt v1` 仍跑通,产出与之前一致
4. test1.png 上 v2 输出应无逗号/分号拼设备的行,无 `device_type=N/A` 行,无 `Heater *2` / `ALL` 这类聚合写法
5. 相同 `interface` 的行在输出里相邻(排序生效)

---

## 8. 风险

- **风险 1**:模型可能继续返回 `index` 字段或漏 `device_type`。analyzer 严格校验会标记失败 —— 这是预期行为,迫使下一版 prompt 修订。
- **风险 2**:Interface 名字粒度模型仍可能跳到引脚信号名(LED+)。prompt 里需举正反例(`Heater` 正例 / `12V`、`LED+` 反例)。
- **风险 3**:`Connector` 末尾连针号过长(>6 针的总线)。允许保留全部针号,不截断。
- **风险 4**:与旧 v2 spec 命名冲突(见开头说明)。本 spec 抢占 v2,旧 spec 若要落地需重新分配版本号。
