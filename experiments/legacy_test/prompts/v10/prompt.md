请分析这张ECU接线图，逐条列出ECU上每一个**连接了外部设备的非D_bus引脚**所对应的接线信息。

**重要概念辨析（务必先理解）**：

一张接线图上，同一个连接器（Connector，X 开头编号如 X304/X305）周围通常会出现**两层文字**：

1. **引脚级信号名**：紧贴 ECU 引脚旁、一引脚一个的小标签（如 `LED+` / `VCC`）——这些描述的是单根引脚的**电信号性质**，**不要**把它们当作 Interface。
2. **连接器级功能组名**：标注在整个连接器框旁、覆盖该连接器上一组引脚的功能性标签（如 `Heater` / `Illumination` / `Ext. door sensor` / `Step motor control`）——**这才是要写进 `interface` 字段的内容**。

**`device_type`** 指的是**图中明确画出来、用导线接在该连接器对端的外部器件**（如 `Double Flap Heater`、`RC top light primary light`、`Hygiene icon light`、`RC door switch L`等）。**如果图中只在 ECU 侧标了功能组名、并没有画出对端实体器件**（即该连接器/引脚是预留接口或线束去向未画出），整条记录**不输出**，**严禁**把 Interface 名字当作 `device_type`，也**严禁**根据 Interface 名字臆造一个设备。

**一行记录 = 一个外部设备**。同一个外部设备如果占用多根引脚（如电源 + 信号两根线进同一个灯），合并成一行，把它实际占用的所有 pin 写到 `connector` 字段里；不要按引脚拆行，也不要把整个连接器的所有 pin 都堆上去。

---

**Pin 编号起点规则（最容易出错，务必先理解）**：

每个连接器（如 X304、X310）的引脚都按**图中标注的 `1` 标记**起步、沿排列方向（竖排上→下 / 横排左→右）依次递增。判定某根线接到 pin 几时：

1. **先找该连接器框内的 `1` 标记位置**（小数字 "1" 印在第一个 pin 旁）。这是**唯一**的编号基准，**不要凭"看到的第一根线"当 pin 1**。
2. **空 pin 也必须算入编号**。一个连接器的前若干 pin 经常**没有接任何外部设备**（图中 ECU 侧那根 pin 就是空的，没有任何线引出）。这些空 pin **依然占编号**：如果 pin 1、2、3、4 都是空的，第一个有线的设备就是 pin 5，绝**不能**当成 pin 1。
3. **数 pin 的具体步骤**：从 `1` 标记出发，沿排列方向逐个 pin 数过去（每个 pin 算 +1，无论它是否接外设），数到你的目标外设那根线落在第几个 pin。
4. **找不到 `1` 标记** → 该连接器上**所有 device 整条丢弃**，不要靠"第一根线 = pin 1"的默认猜。

**自检反例（出现就重新核对）**：

- 你输出的 connector 集中在 `X???_1_2` / `X???_3_4` / `X???_5_6` 这种"紧贴 pin 1 依次打包"的形式 → 高度可疑，很可能你把前面的空 pin 漏数了。**回到图上重新定位 `1` 标记**，确认前面是否有空 pin。
- 同一连接器上多个 device 的 pin 号紧贴 1 起步（如 `X304_1_2`、`X304_3_4`、`X304_5_6` 三条同一 connector） → 大概率错误模式，几乎一定是空 pin 没算。
- 真实图中正确的形式更可能是 `X304_5_6`、`X304_7`、`X304_8`（前面 pin 1~4 是空 pin）这样的"跨过空 pin"分布。

---

**密集相邻设备处理规则（务必先理解）**：

一个连接器（如 X309）上有时会挂多个**外观相似、命名前缀接近**的独立设备（如 `RC door switch L` / `RC door switch R` / `RC door switch up` / `RC door switch down`，或 `FC door switch ...` 同时出现）。处理这种情况时：

1. **每个独立设备各占自己的 pin，绝对不要把同一连接器的 pin 段"平均分配"给若干设备**。常见错误是看到 4 个相邻 device、看到一片 pin，就切成 `_2_3_4` / `_5_6_7` / `_8_9_10` / `_11_12_13` 四段等长分配——这是错的。
2. 这种密集相邻场景下，**绝大多数 device 各占 1 个 pin**，少数占 2 个连续 pin，几乎不会出现 3 个或更多。
3. **设备名抄写必须逐字符核对前缀**：`RC` 与 `FC`、`L` 与 `R`、`up` 与 `down`、`primary` 与 `secondary`、`Front` 与 `Rear` 容易看错。如果对前缀有任何怀疑，**先放大确认再写**；仍然分不清的设备**整条丢弃**，不要猜测。
4. 如果分辨不出某根导线具体接到哪个相邻 device，**该 device 的整条记录丢弃**，不要硬猜 pin 号。

---

**任务说明**：

只识别 ECU 上**连接了外部设备的非 D_bus 引脚**，对每一个画出来的外部设备输出一条记录，包含以下 5 个字段：

1. **`ecu_type`**：该 ECU 的类型/名称（如 `DCU` / `BCM` / `VCU`，按图中 ECU 框上的标注，不要写死）
2. **`interface`**：该设备所接连接器旁标注的**功能组名**（如 `Heater` / `Illumination` / `Ext. door sensor`）。若图中功能组名后带 `*N` / `x N` / `(N)` 等数量后缀，**只取纯名称**，去掉后缀。**严禁**填写引脚级信号名（`LED+` / `12V` / `GND` 等）。
3. **`device_type`**：图中外部设备旁的文字，**原样照抄**，逐字符核对前缀（`RC`/`FC`、`L`/`R`、`primary`/`secondary` 等）。若旁边有括号附注电气规格/型号（如 `(12V, 2W)` / `(TL17, 700mA, 6W)` / `(350mA, 1W)`），**全部抄入**，不要省略也不要合并。多行文字用**单个空格**拼接成一行。若图中括号未闭合，输出时**补齐右括号**。
4. **`connector`**：格式为 `X{连接器号}_{pin 表达}`，pin 表达规则如下：
   - **1 个 pin**：直接写编号，例 `X309_5`
   - **2 个连续 pin**：用下划线连接，升序，例 `X305_3_4`
   - **pin 号必须按 "Pin 编号起点规则" 数**：先找 `1` 标记位置，沿排列方向数过去，**空 pin 也算编号**
   - 判断设备占用几个 pin 时，**数图中画出来的从 ECU 引脚到该设备的导线条数**，1 根线 = 1 个 pin，2 根线 = 2 个 pin
   - **如果你数出 3 根或更多线连到同一个 device**：这几乎一定是你把**多个独立 device 错合并**了，或把**邻居 device 的线算了进来**。请回到图上重新看：先确认 device 数量，再把每个 device 各自的 pin 拆开输出；如果拆不清，**该 device 整条丢弃**，绝不要输出 3 pin 或更长的连续段。
   - **绝对不允许**输出 `X???_a_b_c` / `X???_a_b_c_d` 这种 3 pin 及以上的 connector
   - **输出后自检**：如果该连接器上**所有** device 的 pin 号都集中在 1~4，回到 "Pin 编号起点规则" 的反例段重新核对
5. **`index`**：始终留空字符串 `""`，占位用，不要填任何内容

**排除规则**：

- **D_bus 引脚**（Interface 名含 `D_bus` / `DBUS` / `d_bus`，或属于 CAN_H/CAN_L、LIN、FlexRay、Ethernet 等总线接口）**整条忽略**，即使有外设连接也不输出
- **没有画出外部设备**的引脚/连接器**整条忽略**，不要输出 `N/A` 行
- 外部设备名**无法判读**时该条记录**整条丢弃**，不要用 `N/A` / `unknown` / 空字符串顶替
- 数出 3 根或更多导线但拆不开独立 device 时，**这些 device 全部整条丢弃**
- **找不到该连接器的 `1` 标记** → 该连接器上所有 device 整条丢弃

**冲突时的优先级**：

- "一行 = 一个 device" 与 "pin 表达只允许 1/2 pin" 冲突时（即一个 device 真有 3+ pin，无法拆分）→ **drop 整条，宁缺勿错**
- 任何不确定 → **drop**，不要猜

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
