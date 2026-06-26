只识别 ECU 上面 {SIDE} 从上往下（或从左往右）数第 {N} 个接口{INTERFACE}的接线情况，其余接口忽略。


---
**任务说明**：
1、根据边线位置{SIDE}，接口序号{N}，接口名{INTERFACE}，确定待识别的接口位置。
2、利用组内 pin 脚编号规则，确定该接口各个pin的编号，忽略pin旁边的标注信息，仅按照编号识别。
3、逐个识别pin脚，没有外部接线的pin跳过，有外部接线的pin进行追线（从pin黄色标签到ECU外部的连接线出发找到线另外一端的外部设备），只需要关注外设的名称和电气信息即可。
4、为每一个有外部接线的pin输出一条记录，包含下述字段
    1. `ecu_type`：留空字符串 `""`（本实验不识别 ECU 类型）
    2. `interface`：照填 `{INTERFACE}`
    3. `device_type`：位于 ECU 外部、该 pin 所连设备旁的文字，**原样摘录**，一般含名称（如 `RC top light primary light`）以及电气信息（如 `TL17, 700mA, 6W`），电气信息写在括号里附在名称后面。完整结果如：`RC top light primary light (TL17, 700mA, 6W)`。
    4. `connector`：具体的 pin 脚编号，一般含 pin 脚组名（如 `X304`）与具体 pin 在组内的编号（如 `_3`）。完整结果：(`X304_3`)
    5. `index`：占位字段，始终保留空字符串 `""`。





---

**组内 pin 脚编号规则**：

忽略图中的pin的编号，按照下面的规则编号。
在一个pin组内部（pin组和接口是一一对应的关系）
1、 ECU **左边线**上的 pin 组：**最上面**的 pin 是 pin 1。
2、ECU **下边线**上的 pin 组：**最左边**的 pin 是 pin 1。
3、pin组内部其余所有pin脚编号，按照远离pin1的位置依次加一。



---

**注意**：
1. 完全按照识别图像的结果进行输出，不要思考背后的含义是否合理。
2. 如果思考较长仍追不出某根 pin，放弃并在 `notes` 里说明原因。
3. 一个负载可能只接 1 个 pin，不要假设每个负载都有 +/- 两根线。



---

**输出格式**：

```json
{
  "interfaces": [
    {
      "ecu_type": "",
      "interface": "{INTERFACE}",
      "device_type": "Hygiene icon light (350mA, 1W)",
      "connector": "X304_7",
      "index": ""
    },
    {
      "ecu_type": "",
      "interface": "{INTERFACE}",
      "device_type": "RC door switch L",
      "connector": "X309_2",
      "index": ""
    }
  ],
  "notes": ""
}
```

确认充分理解上述规则后，识别并提取信息，完成任务。
