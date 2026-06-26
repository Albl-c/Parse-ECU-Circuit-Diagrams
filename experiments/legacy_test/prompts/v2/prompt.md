请分析这张ECU接线图,逐条列出ECU上每一个**非D_Bus接口、且图中真实画出了外设**的接线信息,**按"一外设一行"输出**。

**重要概念辨析(务必先理解)**:
- 一张接线图上,紧贴ECU边线、写在引脚旁的标签是该引脚在**ECU侧的Interface名称**(例如 "Step motor"、"Door switch"、"Heater")。它描述的是**这个引脚的功能类别**,**并不**代表图中已经画出对端器件。
- `device_type` 指的是**图中明确画出来、用导线接在该Interface对端的外部器件实体**(例如 "Hygiene icon light"、"RC top light")。
- 如果图中只在ECU侧标了Interface名字、并没有画出对端器件实体,**直接忽略该引脚,不输出**。

---

**任务说明**:对图中ECU上**有外部器件连接**的非D_Bus接口(Interface名称中不包含 "D_bus"、"DBUS"、"d_bus"),每一个对端外设出**一行**。每行包含以下 5 个字段:

1. **ecu_type**:该ECU的名称(如 DCU、BCM、VCU、HEU CM 等,按图中标注)
2. **interface**:ECU侧标的**功能类别名**(如 `Heater`、`Illumination`、`Step motor`、`Door switch`)
   - **禁止**带 `*n` 后缀:`Heater *2` 错,应写 `Heater`
   - **禁止**写到引脚信号位:`LED+`、`12V`、`PWM` 这类信号名**不是** interface,**禁止**填入
3. **device_type**:图中实际画出的外设名称,末尾可用括号附带**图中标注的相关信息**(电气规格 / 位置朝向 / 型号 / 颜色 / 备注等),例如:
   - `Hygiene icon light(12V)`
   - `RC top light secondary light(350mA, 2W)`
   - `Door switch(Left front)`
   - 多项信息用逗号分隔放进**同一对括号**
   - **永远不应**为 `N/A` —— 没画外设的引脚直接忽略,不出行
   - 单元格内**禁止**出现分号 `;`(分号只用在示例文档里)
4. **connector**:格式为 `X<连接器号>_<针1>_<针2>...`
   - 针号必须来自图中标注(从图中标的 1 起算,2、3、4 顺次)
   - 升序拼接:`X304_7_8`,不是 `X304_8_7`
   - 单针设备:`X304_7`
   - 读不出针号时:**只写** `X304`,**禁止**自编 `X304_?_?` 或顺序编号
   - 字母针号合法:`X304_A1_A2`(原样保留图中标记)
5. **index**:**此字段不是你需要从图中识别的内容**。请固定输出空字符串 `""`,不要尝试编号或填入任何内容。该字段保留供下游使用。

---

**行规则**:
- **一外设一行**:X304 上接 4 个灯就出 4 行,各自带自己的针号(`X304_1_2` / `X304_3_4` / `X304_5_6` / `X304_7_8`)
- **禁止**把多个外设用逗号 / 分号拼进同一行的 `device_type`
- **禁止** `*4` / `ALL` 这类聚合写法

**反幻觉约束**:
- ECU 侧 Interface 名字 ≠ 外设。看到 `Step motor` 不能臆造一个 `Step motor` 设备 —— 必须图中真画了对端器件才填 `device_type`
- 括号里的附加信息(电气、位置、型号、颜色等)只在图中明确标注时添加,**不猜**
- 针号只从图中标注读,读不出就只留连接器号,**不猜数字**
- 跳过所有 D_bus / DBUS / d_bus 接口
- `index` 字段一律输出空字符串 `""`,**禁止**自行编号填入

**正反例**:
- ✅ `{"ecu_type": "DCU", "interface": "Heater", "device_type": "Hygiene icon light(12V)", "connector": "X304_7_8", "index": ""}`
- ❌ `{"interface": "Heater *2", ...}`(带 `*n` 聚合)
- ❌ `{"interface": "LED+", ...}`(信号名当成 interface)
- ❌ `{"device_type": "RC top light, Aisle light, Reading light", ...}`(多设备拼一行)
- ❌ `{"device_type": "N/A", ...}`(没外设的行不应出现)
- ❌ `{"connector": "X304_?_?", ...}`(伪针号)
- ❌ `{"index": "7"}`(index 不是你需要识别的内容)

---

**输出格式**:严格 JSON,不要任何额外文字:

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
  "notes": "可选,用于补充识别过程中的不确定项或备注(模型可酌情填写或留空)"
}
```

请立即开始分析,直接输出 JSON 结果。
