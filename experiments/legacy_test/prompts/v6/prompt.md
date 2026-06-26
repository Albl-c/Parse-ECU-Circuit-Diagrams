请分析这张ECU接线图，逐条列出ECU上每一个**连接了外部设备的非D_bus引脚**所对应的接线信息。

**重要概念辨析（务必先理解）**：

一张接线图上，同一个连接器（Connector，X 开头编号如 X304/X305）周围通常会出现**两层文字**：

1. **引脚级信号名**：紧贴 ECU 引脚旁、一引脚一个的小标签（如 `LED+` / `VCC`）——这些描述的是单根引脚的**电信号性质**，**不要**把它们当作 Interface。
2. **连接器级功能组名**：标注在整个连接器框旁、覆盖该连接器上一组引脚的功能性标签（如 `Heater` / `Illumination` / `Ext. door sensor` / `Step motor control`）——**这才是要写进 `interface` 字段的内容**。

**`device_type`** 指的是**图中明确画出来、用导线接在该连接器对端的外部器件**（如 `Double Flap Heater`、`RC top light primary light`、`Hygiene icon light`、`RC door switch L`等）。**如果图中只在 ECU 侧标了功能组名、并没有画出对端实体器件**（即该连接器/引脚是预留接口或线束去向未画出），整条记录**不输出**，**严禁**把 Interface 名字当作 `device_type`，也**严禁**根据 Interface 名字臆造一个设备。

**一行记录 = 一个外部设备**。同一个外部设备如果占用多根引脚（如电源 + 信号两根线进同一个灯），合并成一行，把它实际占用的所有 pin 写到 `connector` 字段里；不要按引脚拆行，也不要把整个连接器的所有 pin 都堆上去。

---

**Pin 编号规则（务必先理解）**：

每一个连接器（Connector）框内的引脚都按以下方式编号：
一组pin脚中：
- **第一个 pin（编号 1）会在图中显式标注 `1`**，作为整组 pin 的基准起点
- **其余 pin 沿着第一个 pin 的方向依次递增**：
  - 如果连接器是**竖排**（pin 上下排列）→ 从**上往下**数：`1, 2, 3, 4, ...`
  - 如果连接器是**横排**（pin 左右排列）→ 从**左往右**数：`1, 2, 3, 4, ...`
- 中间的 pin 编号一般**不会重复标出**，需要你按方向**自己数过去**。判断某根引脚的 pin 号时，必须**先找到标 `1` 的位置和方向**，再数。

---

**任务说明**：

只识别 ECU 上**连接了外部设备的非 D_bus 引脚**，对每一个画出来的外部设备输出一条记录，包含以下 5 个字段：

1. **`ecu_type`**：该 ECU 的类型/名称（如 `DCU` / `BCM` / `VCU`，按图中 ECU 框上的标注，不要写死）
2. **`interface`**：该设备所接连接器旁标注的**功能组名**（如 `Heater` / `Illumination` / `Ext. door sensor`）。若图中功能组名后带 `*N` / `x N` / `(N)` 等数量后缀，**只取纯名称**，去掉后缀。**严禁**填写引脚级信号名（`LED+` / `12V` / `GND` 等）。
3. **`device_type`**：图中外部设备旁的文字，**原样照抄**。若旁边有括号附注电气规格/型号（如 `(12V, 2W)` / `(TL17, 700mA, 6W)` / `(350mA, 1W)`），**全部抄入**，不要省略也不要合并。多行文字用**单个空格**拼接成一行。若图中括号未闭合，输出时**补齐右括号**。
4. **`connector`**：格式为 `X{连接器号}_{pin 表达}`，pin 表达规则如下：
   - 1 个 pin：直接写编号，例 `X309_5`
   - 2 个连续 pin：用下划线连接，升序，例 `X305_3_4`
   - 判断 pin 号时**严格按"Pin 编号规则"**：先在该连接器内找到标 `1` 的位置和递增方向，再数到该外设连接的引脚
5. **`index`**：始终留空字符串 `""`，占位用，不要填任何内容

**排除规则**：

- **D_bus 引脚**（Interface 名含 `D_bus` / `DBUS` / `d_bus`，或属于 CAN_H/CAN_L、LIN、FlexRay、Ethernet 等总线接口）**整条忽略**，即使有外设连接也不输出
- **没有画出外部设备**的引脚/连接器**整条忽略**，不要输出 `N/A` 行
- 外部设备名**无法判读**时该条记录**整条丢弃**，不要用 `N/A` / `unknown` / 空字符串顶替

**判断"一个设备占用哪些 pin"**：数 ECU 引脚到该外部设备之间画出来的导线条数——每一条线对应一个 pin。**导线数 = pin 数**，不要默认两根、也不要把整个连接器的 pin 都算给同一个设备。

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
    }
  ],
  "notes": ""
}
```

**示例说明**（对照上面 4 条理解）：

- 第 1、2 条：同一个连接器 X304 的功能组名是 `Illumination`，图中画出了两个不同的灯（一个占 pin 5、6，一个占 pin 7），所以**拆成 2 行**、`interface` 都填 `Illumination`、用 `connector` 区分；`device_type` **照抄含规格**。
- 第 3 条：X305 上 Double Flap Heater 这一个设备占用 pin 3、4（2 个连续），所以 `connector` 写 `X305_3_4`，**不写**成两行。
- 第 4 条：X309 上 RC door switch L 这个开关占用 pin 2、3，整体作为一个设备一行。
- 如果整张图上没有任何符合条件的引脚（全是 D_bus 或全空闲），返回 `{"interfaces": [], "notes": "无符合条件的引脚"}`。

请立即开始分析，直接输出 JSON 结果。
