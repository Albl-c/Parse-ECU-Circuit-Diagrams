请分析这张ECU接线图，逐条列出ECU上每一个**非D_Bus接口（Interface）**的接线信息。

**重要概念辨析（务必先理解）**：
- 一张接线图上，紧贴ECU边线、写在引脚旁的标签是该引脚在**ECU侧的Interface名称**（例如 "Step motor control A+"、"Door switch"、"Heater PWM"），它描述的是**这个引脚的功能/信号用途**，并不代表图中已经画出了一个真实的外部器件。
- `connected_device` 指的是**图中明确画出来、用导线接在该Interface对端的外部器件/部件**（例如继电器盒、温度传感器、灯、保险丝、马达本体等）。
- 如果图中只在ECU侧标了Interface名字、并没有画出对端的外部器件实体（仅是预留接口/线束去向未画出），`connected_device` 必须填 `"N/A"`，**严禁把Interface名字当作connected_device**，也**严禁根据Interface名字臆造一个设备**（如看到 "Step motor control" 就编造一个 "Step motor" 设备）。

**任务说明**：
重点提取图中ECU上**有外部器件连接**的非D_Bus接口（Interface名称中不包含 "D_bus"、"DBUS"、"d_bus" 等字样）。对每一条这样的接口，输出一条记录，包含以下五个字段：
1. **ecu_type**：该ECU的类型/名称（如 DCU、BCM、VCU 等，按图中标注）
2. **interface**：该接口在ECU侧的Interface名称（即引脚旁写的功能/信号名）
3. **connected_device**：图中真实画出、连接在该Interface对端的外部器件类型/名称
4. **connector**：该Interface所在的连接器编号（以 X 开头，如 X307、X304）
5. **index**：该Interface在该连接器上的引脚编号/索引（如 "1"、"12"、"A5"；整组连接器作为一个信号且未细分时可写 "ALL"）

**输出规则**：
- **优先输出有外部器件连接的非D_Bus接口**：图中清楚画出对端器件的，必须列出
- **没有外设连接的非D_Bus接口可以省略**；如果你也识别出了并希望保留，请将 `connected_device` 填为 `"N/A"`（仍然算合法记录）
- 严禁把 ECU 侧的 Interface 名字（如 "Step motor control"）当作 connected_device，也严禁根据 Interface 名字臆造一个对端器件
- 同一连接器内按 index 升序排列；记录按 ecu_type → connector → index 排序
- 不确定或图中无法识别的非必要字段填 `"N/A"`，禁止臆造
- 必须严格按照下面的JSON格式输出，不要添加任何其他文字
- 确保JSON格式正确，可被解析

**输出格式**：
```json
{
  "interfaces": [
    {
      "ecu_type": "DCU",
      "interface": "Step motor control A+",
      "connected_device": "N/A",
      "connector": "X307",
      "index": "1"
    },
    {
      "ecu_type": "DCU",
      "interface": "Step motor control A-",
      "connected_device": "N/A",
      "connector": "X307",
      "index": "2"
    },
    {
      "ecu_type": "DCU",
      "interface": "RC backwall light +",
      "connected_device": "RC backwall light",
      "connector": "X304",
      "index": "1"
    }
  ],
  "total_interfaces": 3,
  "notes": "任何需要补充说明的内容（可选）"
}
```

请立即开始分析，直接输出JSON结果。
