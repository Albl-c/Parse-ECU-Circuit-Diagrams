# litellm 代理转发 Qwen3.6-plus 与 Anthropic SDK 响应格式兼容性分析

## 问题概述

Claude Code CLI（以及其他使用 `anthropic` Python SDK 的应用）通过环境变量配置 litellm 代理：

```
ANTHROPIC_BASE_URL=http://10.183.155.11:4001
ANTHROPIC_MODEL=qwen3.6-plus
ANTHROPIC_AUTH_TOKEN=sk-X8aaw7hiZkeHYjdTWQXtTw
```

litellm proxy 将 Anthropic API 格式的请求转发给 Qwen3.6-plus 后端，但**返回的响应格式与 Anthropic SDK 期望的 schema 存在不兼容**。

## 实际响应（实验验证）

```json
{
  "id": "chatcmpl-192ca422-...",
  "type": "message",
  "role": "assistant",
  "model": "qwen3.6-plus",
  "content": [
    {
      "type": "thinking",          // ← 问题 1：非标准 content block type
      "thinking": "Here's a thinking process...",
      "signature": null             // ← 问题 2：非标准字段
    },
    {
      "type": "text",
      "text": "Hi! How can I help you today? 😊",
      "citations": null             // ← 问题 3：多余 null 字段
    }
  ],
  "stop_reason": "end_turn",
  "stop_details": null,            // ← 问题 4：多余 null 字段
  "container": null,               // ← 问题 5：多余 null 字段
  "stop_sequence": null,
  "usage": {
    "cache_creation": null,         // ← 问题 6：大量多余 null 字段
    "cache_creation_input_tokens": null,
    "cache_read_input_tokens": null,
    "inference_geo": null,
    "server_tool_use": null,
    "service_tier": null,
    ...
  }
}
```

## 不兼容点逐项分析

### 问题 1：`type: "thinking"` Content Block — 核心不兼容

**现象**：litellm 返回了 `type: "thinking"` 的 content block，用于承载模型的思考过程（类似 Claude 的 `reasoning_content` 或 OpenRouter 的 thinking 扩展）。

**Anthropic SDK 期望的标准 content block types**：
- `"text"` — 文本
- `"image"` — 图像
- `"tool_use"` — 工具调用
- `"tool_result"` — 工具结果
- `"document"` — 文档（新版 SDK）

**`"thinking"` 不是 Anthropic API 官方支持的 content block type**。虽然 SDK 0.111.0 在解析时容忍了未知 type（没有直接报错），但：

1. **流式响应问题**：在 stream 模式下，thinking block 可能触发 SDK 的 `UnknownBlock` 警告或解析错误
2. **Claude Code 行为**：Claude Code 期望从 thinking block 获取 reasoning，但 Qwen 的 thinking 格式（纯文本）与 Claude 原生 thinking 的格式（结构化的 thinking + signature）不同
3. **签名缺失**：`"signature": null` — Claude 原生 thinking block 的 signature 是一个加密签名，用于验证 thinking 未被篡改。Qwen 返回 null 表示不支持

### 问题 2：`stop_details` 等额外 null 字段

Anthropic SDK 的 `Message` model 使用了 Pydantic 的 `extra="allow"` 模式，所以**额外 null 字段本身不导致解析失败**。但在**严格模式**或**特定 SDK 版本**下可能引发问题：

- `stop_details`: Anthropic 官方用 `stop_reason` 就够了
- `container`: 不存在于官方 schema 中
- 这些字段可能是 litellm 为了统一不同后端响应格式而添加的

### 问题 3：`usage` 中大量 null 字段

Anthropic 的 `Usage` 对象只包含实际使用的 token 计数。litellm 返回了所有可能的字段（包括 null），这在**旧版 SDK**或**严格类型校验**下可能报错。

## 根因

litellm proxy 的 Anthropic 格式适配层（`/v1/messages` 端点）做了以下转换：

1. 将 Qwen 原生的 `reasoning_content` 字段转换为 Anthropic 风格的 `thinking` content block
2. 统一填充所有可能的响应字段（包括 null），以匹配 Anthropic 的完整 schema
3. 但 Qwen 的 thinking 输出是**纯文本**，不是 Claude 原生 thinking 的 `{"thinking": "...", "signature": "..."}` 结构

## 解决方案（按优先级排序）

### 方案 A：litellm proxy 端配置修改（推荐）

在 litellm proxy 的 `config.yaml` 中配置 Qwen 模型的 `litellm_params`：

```yaml
model_list:
  - model_name: qwen3.6-plus
    litellm_params:
      model: openai/qwen3.6-plus     # 走 OpenAI 兼容协议
      api_base: https://xxx.qwen.ai/v1
      api_key: os.environ/QWEN_API_KEY
    # ↓ 关键：控制响应格式转换
    model_info:
      mode: chat                     # 明确为 chat 模式
      drop_params: true              # 丢弃不支持的参数
      # ↓ 禁止将 reasoning_content 转换为 thinking block
      # 或在转换时去掉 signature 字段
```

**如果 litellm 使用 `openai/` 前缀转发 Qwen**（走 OpenAI 兼容协议），需要在 litellm 侧配置**响应格式映射**：

```yaml
# config.yaml - litellm proxy
# 方式 1：自定义输出转换
model_list:
  - model_name: qwen3.6-plus
    litellm_params:
      model: openai/qwen3.6-plus
      ...
    output_transform:
      # 将 reasoning_content 移到 text 中，不生成 thinking block
      strip_reasoning: true
```

**具体需要 litellm 管理员确认的修改**：
1. 检查 `config.yaml` 中 Qwen 模型的 `model_info.mode` 是否正确
2. 设置 `drop_params: true` 防止发送不支持的参数
3. 配置响应转换，去掉 `type: "thinking"` block 或将 thinking 内容合并到 text 中

### 方案 B：客户端容忍 thinking block（Claude Code 侧）

如果 litellm 端无法修改，客户端需要能容忍 `type: "thinking"` block：

**对于 Claude Code CLI**：
- Claude Code 2.1.191.072 的 SDK 内部处理未知 content type 时是**宽松的**（`extra="allow"`）
- 实际测试中，`anthropic==0.111.0` 成功解析了含 thinking block 的响应
- **但如果遇到流式解析错误或 thinking block 导致 tool use 解析失败，则必须改 litellm 端**

### 方案 C：绕过 litellm 的 Anthropic 格式转换

直接走 OpenAI 兼容端点，不使用 `/v1/messages`：

```bash
# 方案 C1：修改环境变量，让 Claude Code 使用 OpenAI 格式
# 这需要将 litellm 切换到 OpenAI 兼容模式
export OPENAI_BASE_URL=http://10.183.155.11:4001/v1
export OPENAI_API_KEY=sk-X8aaw7hiZkeHYjdTWQXtTw
```

但 **Claude Code CLI 本身只支持 Anthropic 格式**，不能直接切 OpenAI 格式。此方案仅适用于项目代码（如 dcu_wiring_extract）。

### 方案 D：中间转换代理

在 litellm proxy 和 Claude Code 之间加一层轻量转换代理：

```python
# proxy_transform.py — 简单 Flask 代理
@app.route("/v1/messages", methods=["POST"])
def forward():
    resp = litellm_client.messages.create(**request.json)
    # 移除 thinking block
    resp["content"] = [
        block for block in resp["content"]
        if block.get("type") != "thinking"
    ]
    # 移除多余 null 字段
    resp = {k: v for k, v in resp.items() if v is not None}
    return jsonify(resp)
```

## 推荐执行路径

1. **联系 litellm 管理员**，要求在 `config.yaml` 中为 Qwen 模型：
   - 添加 `drop_params: true`
   - 配置响应转换，去掉 `thinking` type block（或合并到 `text` 中）
2. **短期 workaround**：在当前会话中设置环境变量覆盖 thinking 行为（如果 Qwen 支持）
3. **验证修复**：用上述测试脚本重新发请求，确认响应中不再出现 `type: "thinking"` block

## 参考

- litellm proxy 地址：`http://10.183.155.11:4001`
- litellm 进程：`/app/.venv/bin/python3 /app/.venv/bin/litellm --config=/app/config.yaml --port=4001`
- Anthropic SDK 版本：`0.111.0`
- Qwen 模型 ID：`qwen3.6-plus`（在 litellm 中 `owned_by: "openai"`）
