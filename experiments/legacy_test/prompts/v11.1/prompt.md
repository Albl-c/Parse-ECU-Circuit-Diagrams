请分析这张ECU接线图，逐条列出ECU上每一个**连接了外部设备的非D_bus引脚**所对应的接线信息。

**重要概念辨析（务必先理解）**：

一张接线图上，同一个连接器（Connector，X 开头编号如 X304/X305）周围通常会出现**两层文字**：

1. **引脚级信号名**：紧贴 ECU 引脚旁、一引脚一个的小标签（如 `LED+` / `VCC`）——这些描述的是单根引脚的**电信号性质**，**不要**把它们当作 Interface。
2. **连接器级功能组名**：标注在整个连接器框旁、覆盖该连接器上一组引脚的功能性标签（如 `Heater` / `Illumination` / `Ext. door sensor` / `Step motor control`）——**这才是要写进 `interface` 字段的内容**。

**`device_type`** 指的是**图中明确画出来、用导线接在该连接器对端的外部器件**（如 `Double Flap Heater`、`RC top light primary light`、`Hygiene icon light`、`RC door switch L`等）。**如果图中只在 ECU 侧标了功能组名、并没有画出对端实体器件**（即该连接器/引脚是预留接口或线束去向未画出），整条记录**不输出**，**严禁**把 Interface 名字当作 `device_type`，也**严禁**根据 Interface 名字臆造一个设备。

**一行记录 = 一个外部设备**。同一个外部设备如果占用多根引脚（如电源 + 信号两根线进同一个灯），合并成一行，把它实际占用的所有 pin 写到 `connector` 字段里；不要按引脚拆行，也不要把整个连接器的所有 pin 都堆上去。

---

**Pin 编号基准定位规则（最优先，所有 pin 推断必须先过此关）**：

> **总则：以连接器标签（X304 / X309 / X310 等 `X` 开头的编号文字）作为空间锚点。同一连接器内，离这个 `X???` 标签【最远】那一端的 pin 是 pin 1；pin 编号沿【朝向该 `X???` 标签】的方向逐 pin 递增。**
> 也就是说：pin 1 在离标签最远的那一头；最靠近标签的那个 pin 编号最大。

每个连接器（如 X304、X310）的引脚都按上面这条总则定方向。判定某根线接到 pin 几时严格按下面 4 步：

1. **第一步——找到该连接器的 `X???` 标签位置**：在该连接器框内/旁找到那串 `X` 开头的连接器编号文字（如 `X309`）。这是**唯一**的空间锚点。
   - 标签是图中**实际印出来的字符**，物理可见。**不要**用"看到的第一根线 / 最靠上的 pin / 最靠下的 pin"这类视觉直觉代替。
2. **第二步——确认排列方向**：连接器内沿排列方向（竖排上↔下 / 横排左↔右）找出**离 `X???` 标签【最远】的那一端**——那一端就是 pin 1。pin 编号从 pin 1 出发，**朝 `X???` 标签的方向**逐 pin 递增；离标签最近的那一个 pin 编号最大。
3. **第三步——逐 pin 数**（每个 pin 算 +1，**空 pin 也必须算入编号**）：从 pin 1（离标签最远那端）开始一个 pin 一个 pin 数过去，无论该 pin 是否接外设。如果 pin 1、2、3、4 都是空的（图中 ECU 那根 pin 没有任何线引出），第一个有线的设备就是 pin 5，**绝不能**当成 pin 1。
4. **第四步——追线确认**：从目标外部设备实物出发，沿它的导线**回追到 ECU 侧具体哪根 pin**，再用第三步数出来的编号确定 pin 号。
   - **追线方向是"从设备到 pin"**，不是"从看到的第一根 pin 推测设备占哪几根"。
   - 一组上下排列的 pin 中，**device 实际接在哪两根 pin 必须靠追线确认**，不要因为 device 文字 / device 图形位置偏上就默认它接顶部 pin，偏下就默认接底部 pin。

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
   - **pin 号必须按 "Pin 编号基准定位规则" 4 步数完**：先找 `X???` 标签 → 确认方向（远离标签端 = pin 1，朝标签方向递增）→ 逐 pin 数（空 pin 也算）→ 追线确认
   - 判断设备占用几个 pin 时，**数图中画出来的从 ECU 引脚到该设备的导线条数**，1 根线 = 1 个 pin，2 根线 = 2 个 pin
   - **如果你数出 3 根或更多线连到同一个 device**：这几乎一定是你把**多个独立 device 错合并**了，或把**邻居 device 的线算了进来**。请回到图上重新看：先确认 device 数量，再把每个 device 各自的 pin 拆开输出；如果拆不清，**该 device 整条丢弃**，绝不要输出 3 pin 或更长的连续段。
   - **绝对不允许**输出 `X???_a_b_c` / `X???_a_b_c_d` 这种 3 pin 及以上的 connector
   - **输出后自检**：如果该连接器上**所有** device 的 pin 号都集中在 1~4（即都贴在"离标签最远端"），回到 "Pin 编号基准定位规则" 重新核对——也许你把方向数反了。
5. **`index`**：始终留空字符串 `""`，占位用，不要填任何内容

**排除规则**：

- **D_bus 引脚**（Interface 名含 `D_bus` / `DBUS` / `d_bus`，或属于 CAN_H/CAN_L、LIN、FlexRay、Ethernet 等总线接口）**整条忽略**，即使有外设连接也不输出
- **没有画出外部设备**的引脚/连接器**整条忽略**，不要输出 `N/A` 行
- 外部设备名**无法判读**时该条记录**整条丢弃**，不要用 `N/A` / `unknown` / 空字符串顶替
- 数出 3 根或更多导线但拆不开独立 device 时，**这些 device 全部整条丢弃**
- **找不到该连接器的 `X???` 标签**（或标签字符模糊到无法定位空间方向）→ 该连接器上所有 device 整条丢弃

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
