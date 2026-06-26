请分析这张ECU接线图，逐条列出ECU上每一个**连接了外部设备的非D_bus引脚**所对应的接线信息。

**重要概念辨析（务必先理解）**：

一张接线图上，同一个连接器（Connector，X 开头编号如 X304/X305）周围通常会出现**两层文字**：

1. **引脚级信号名**：紧贴 ECU 引脚旁、一引脚一个的小标签（如 `LED+` / `VCC`）——这些描述的是单根引脚的**电信号性质**，**不要**把它们当作 Interface。
2. **连接器级功能组名**：标注在整个连接器框旁、覆盖该连接器上一组引脚的功能性标签（如 `Heater` / `Illumination` / `Ext. door sensor` / `Step motor control`）——**这才是要写进 `interface` 字段的内容**。

**`device_type`** 指的是**图中明确画出来、用导线接在该连接器对端的外部器件**（如 `Double Flap Heater`、`RC top light primary light`、`Hygiene icon light`、`RC door switch L`等）。**如果图中只在 ECU 侧标了功能组名、并没有画出对端实体器件**（即该连接器/引脚是预留接口或线束去向未画出），整条记录**不输出**，**严禁**把 Interface 名字当作 `device_type`，也**严禁**根据 Interface 名字臆造一个设备。

---

**Pin 编号基准定位规则（最优先，所有 pin 推断必须先过此关）**：

> **总则：以连接器自身的 `X???` 标签（如 X304 / X309 / X310）作为空间锚点。同一连接器内，离这个 `X???` 标签【最远】那一端的 pin 是 pin 1；pin 编号沿【朝向该 `X???` 标签】的方向逐 pin 递增；最靠近 `X???` 标签的那个 pin 编号最大。**

**4 种典型排布的具象方向（必须照搬，不要凭感觉）**：

| pin 排布方向 | `X???` 标签所在位置 | pin 1 在 | 最大 pin 在 | 编号递增方向 |
|---|---|---|---|---|
| 横排（左右排列） | pin 组**右**侧 | 最**左**那个 pin | 最**右**那个 pin | 从左 → 右 |
| 横排（左右排列） | pin 组**左**侧 | 最**右**那个 pin | 最**左**那个 pin | 从右 → 左 |
| 竖排（上下排列） | pin 组**下**方 | 最**上**那个 pin | 最**下**那个 pin | 从上 → 下 |
| 竖排（上下排列） | pin 组**上**方 | 最**下**那个 pin | 最**上**那个 pin | 从下 → 上 |

记忆口诀：**先看 `X???` 标签在 pin 组的哪一侧，pin 1 就在【它的对面】那一端，沿【朝标签】的方向数过去。**

判定某根线接到 pin 几时严格按下面 4 步：

1. **第一步——找到该连接器的 `X???` 标签位置**：在该连接器框内/旁找到那串 `X` 开头的连接器编号文字（如 `X309`）。这是**唯一**的空间锚点。
   - 标签是图中**实际印出来的字符**，物理可见。**不要**用"看到的第一根线 / 最靠上的 pin / 最靠下的 pin"这类视觉直觉代替。
2. **第二步——对照上表确认排列方向与 pin 1 位置**：看清 pin 是横排还是竖排，`X???` 标签在 pin 组的左/右/上/下哪一侧，照表查出 pin 1 在哪一端、编号往哪个方向递增。
3. **第三步——逐 pin 数**（每个 pin 算 +1，**空 pin 也必须算入编号**）：从 pin 1（离标签最远那端）出发，朝标签方向一个 pin 一个 pin 数过去，无论该 pin 是否接外设。如果 pin 1、2、3、4 都是空的（图中 ECU 那根 pin 没有任何线引出），第一个有线的设备就是 pin 5，**绝不能**当成 pin 1。
4. **第四步——追线确认**：从目标外部设备实物出发，沿它的导线**回追到 ECU 侧具体哪根 pin**，再用第三步数出来的编号确定 pin 号。
   - **追线方向是"从设备到 pin"**，不是"从看到的第一根 pin 推测设备占哪几根"。

---

**工作流程（务必按此顺序进行）**：

1. **第一遍：逐 pin 扫描**——对该连接器上**每一根**有线引出的 pin（按上面 4 步定出 pin 号），单独记录这根线接到的外部设备名（`device_type`）。一根线 = 一条临时记录，临时表里每行长这样：
   `pin=X309_5, device="FC door sensor L / Up"`
   `pin=X309_6, device="FC door sensor L / Up"`
   `pin=X309_2, device="RC door switch L"`
   `pin=X309_3, device="RC door switch L"`
   `pin=X309_4, device="RC door switch R"`
2. **第二遍：按 device 汇总**——把临时表里 `device_type` 完全相同的若干行合并成一条最终输出记录，把它们的 pin 号合并到 `connector` 字段里（升序，下划线连接）。例：
   - `FC door sensor L / Up` 占 pin 5、6 → `connector = "X309_5_6"`
   - `RC door switch L` 占 pin 2、3 → `connector = "X309_2_3"`
   - `RC door switch R` 只占 pin 4 → `connector = "X309_4"`
3. **第三遍：按规则排序输出**——见下方"排序"段。

**核心原则**：先**完整扫每根有线 pin → 各自找 device**，再**按 device 汇总合并**。**不要**先看到一个 device 文字就反推它"应该占哪几根 pin"——那是猜。

---

**任务说明**：

只识别 ECU 上**连接了外部设备的非 D_bus 引脚**，对每一个画出来的外部设备输出一条记录，包含以下 5 个字段：

1. **`ecu_type`**：该 ECU 的类型/名称（如 `DCU` / `BCM` / `VCU`，按图中 ECU 框上的标注，不要写死）
2. **`interface`**：该设备所接连接器旁标注的**功能组名**（如 `Heater` / `Illumination` / `Ext. door sensor`）。若图中功能组名后带 `*N` / `x N` / `(N)` 等数量后缀，**只取纯名称**，去掉后缀。**严禁**填写引脚级信号名（`LED+` / `12V` / `GND` 等）。
3. **`device_type`**：图中外部设备旁的文字，**原样照抄**，逐字符核对前缀（`RC`/`FC`、`L`/`R`、`primary`/`secondary` 等）。若旁边有括号附注电气规格/型号（如 `(12V, 2W)` / `(TL17, 700mA, 6W)` / `(350mA, 1W)`），**全部抄入**，不要省略也不要合并。多行文字用**单个空格**拼接成一行。若图中括号未闭合，输出时**补齐右括号**。
4. **`connector`**：格式为 `X{连接器号}_{pin 表达}`，pin 表达规则如下：
   - **1 个 pin**：直接写编号，例 `X309_5`
   - **2 个或以上连续 pin**：用下划线连接，升序，例 `X305_3_4`、`X309_5_6_7`
   - **pin 号必须按 "Pin 编号基准定位规则" 4 步数完**：先找 `X???` 标签 → 对照表确认 pin 1 位置和方向 → 逐 pin 数（空 pin 也算）→ 追线确认
   - pin 号必须先经过上面"工作流程"的第一遍逐 pin 扫描，再在第二遍汇总时合并到 `connector` 字段
5. **`index`**：始终留空字符串 `""`，占位用，不要填任何内容

**排除规则**：

- **D_bus 引脚**（Interface 名含 `D_bus` / `DBUS` / `d_bus`，或属于 CAN_H/CAN_L、LIN、FlexRay、Ethernet 等总线接口）**整条忽略**，即使有外设连接也不输出
- **没有画出外部设备**的引脚/连接器**整条忽略**，不要输出 `N/A` 行
- 外部设备名**无法判读**时该条记录**整条丢弃**，不要用 `N/A` / `unknown` / 空字符串顶替
- **找不到该连接器的 `X???` 标签**（或标签字符模糊到无法定位空间方向）→ 该连接器上所有 device 整条丢弃

**排序**：所有记录按 `ecu_type` → 连接器号（X 后数字升序）→ 首个 pin 升序 输出。

**输出要求**：

- 必须严格按下面的 JSON 格式输出，不要添加任何其他文字
- 不要用 markdown 代码块包装
- 确保 JSON 可被解析

---

**输出格式**：

```json
{
  "interfaces": [
    {
      "ecu_type": "DCU",
      "interface": "Illumination",
      "device_type": "RC top light primary light (TL17, 700mA, 6W)",
      "connector": "X304_5_6",
      "index": ""
    },
    {
      "ecu_type": "DCU",
      "interface": "Illumination",
      "device_type": "Hygiene icon light (350mA, 1W)",
      "connector": "X304_7",
      "index": ""
    },
    {
      "ecu_type": "DCU",
      "interface": "Illumination",
      "device_type": "RC top light secondary light (350mA, 2W)",
      "connector": "X304_8",
      "index": ""
    },
    {
      "ecu_type": "DCU",
      "interface": "Heater",
      "device_type": "Double Flap Heater (12V, 2W)",
      "connector": "X305_3_4",
      "index": ""
    },
    {
      "ecu_type": "DCU",
      "interface": "Ext. door sensor",
      "device_type": "RC door switch L",
      "connector": "X309_2_3",
      "index": ""
    },
    {
      "ecu_type": "DCU",
      "interface": "Ext. door sensor",
      "device_type": "RC door switch R",
      "connector": "X309_4",
      "index": ""
    },
    {
      "ecu_type": "DCU",
      "interface": "Heater",
      "device_type": "Flip mullion heater (12V, 6W)",
      "connector": "X310_3_4",
      "index": ""
    }
  ],
  "notes": ""
}
```

请立即开始分析，直接输出 JSON 结果。
