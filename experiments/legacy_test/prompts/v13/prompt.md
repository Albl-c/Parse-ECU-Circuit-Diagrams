识别并提取该 ECU 接线图相关信息。

---

**任务说明**：

仅识别 ECU 上面**连接了外设（在ECU外部有接线）的非 D_bus 接口**的相关信息。
对每一个非空（有接线）pin 脚，提取下列信息，并输出一条记录，包含下面 5 个字段。

1. **`ecu_type`**：ECU 一般位于图片的右上方，ECU Type 是 ECU 的类型名称（如 `DCU`）。
2. **`interface`**：标注在 ECU 内部的接口名（如 `Heater` / `Illumination` / `Ext. door sensor`）。
3. **`device_type`**：位于ECU的外部的设备旁边的文字，**原样摘录**，一般包含名称（如 `RC top light primary light`、`FC door sensor R / Down`）以及相关电气信息（如 `TL17, 700mA, 6W`），电气信息写在括号里面，附在名称后面。`device_type` 完整结果：`RC top light primary light (TL17, 700mA, 6W)`。
4. **`connector`**：具体的 pin 脚编号，一般包含 pin 脚组名（如 `X304`）和具体该 pin 脚在组内的具体编号（如 `_3`）。`connector` 完整结果：`X304_3`。
5. **`index`**：占位字段，始终保留空字符串 `""`。

---

**识别工作流**：

1. **先确定 `ecu_type`**，然后沿着 ECU 的边线找到所有**连接外设（有接线）的 interface**，并记录作为**待识别项**（如 `Heater` / `Illumination` / `Ext. door sensor`）。发现多个重名的 interface 是正常的，因为一个 ECU 上面可能存在多个功能相同的接口，你可以通过编号来帮助你记录。

2. **遍历每一个待识别项**：找到该 interface 下所有**有外部接线的 pin 脚**，并通过"组内 pin 脚编号规则"确定编号，并创建**待追线项**（如 `X304_1`, `X304_3`, `X304_4`）。依照待追线项，逐一完成接线，并输出一条记录。例：

   ```json
   {
     "ecu_type": "DCU",
     "interface": "Illumination",
     "device_type": "Hygiene icon light (350mA, 1W)",
     "connector": "X304_7",
     "index": ""
   }
   ```

   **完成当前待识别项（接口）的全部 pin 脚追线，再进行下一个 interface 的追线。**

---

**组内 pin 脚编号规则**：

1. 一组 pin 脚中会存在一个 pin **标注有编号数字 "1"**（在 pin 脚标签内部）。其余 pin 按照 pin 1 确定自己的编号，**远离 pin 1 的方向，pin 脚编号依次加 1**（**未接线的 pin 也要进行计算加 pin 的序列**）。
2. 一组 pin 中，一般**最上面**（在 ECU 的左边线的pin组）/**最左边**的 pin（在 ECU 的下边线的pin组）是 pin 1，其余的 pin 按照 pin 1 定位，定位规则同上。

---

**注意**：

1. 如果有思考较长也不能追线成功的 pin，请放弃，并在 `notes` 里面说明原因。
2. **一个 pin 脚只会连接一个外设，但是一个外设可以连接多个pin脚，具体连接数目依照图片判定。`X304_2` 和 `X305_2` **不算一个 pin**，它们不是一个组的。
3. 完全按照识图结果输出，不要过度思考电气原理。


---

**输出格式**：

```json
{
  "interfaces": [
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
    }
  ],
  "notes": ""
}
```

确认充分理解上述规则后，识别并提取信息，完成任务。
