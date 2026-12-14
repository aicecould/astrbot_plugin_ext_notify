# astrbot_plugin_ext_notify

一个轻量的 AstrBot 外部消息接入插件，为外部应用或自动化脚本提供通用 HTTP 通知入口。支持通过目标会话当前配置的模型与人设进行人格化转述（或直接投递原文），并将通知纳入目标会话的对话历史，便于后续直接在聊天中追问。

外部消息仅作为待处理数据，不会获得 Agent 工具执行权限。

## 环境要求

- AstrBot `>= 4.30.0, < 5`
- 目标消息平台已启用且支持主动发送消息（如 `weixin_oc` 需确保目标会话已有有效的 `context_token`）

## 安装与配置

1. 在 AstrBot WebUI 的 **插件** 页面通过仓库地址安装：
   ```text
   https://github.com/aicecould/astrbot_plugin_ext_notify
   ```
   或直接将本仓库放至 `AstrBot/data/plugins/astrbot_plugin_ext_notify/` 后重载插件。

2. 打开插件配置页，按需填写：

| 配置项 | 说明 | 默认值 |
|---|---|---|
| `target_umo` | 必填。目标会话 UMO（可在下拉框直接选择） | `""` |
| `extra_token` | 可选。插件级二次鉴权 Token，填写后请求需附带 `X-Notify-Token` | `""` |
| `notify_system_prompt` | LLM 模式附加在人设后的转述约束提示词 | 内置默认值 |
| `max_context_messages` | LLM 模式生成时附带的最近历史消息条数；`0` 表示不额外置入历史上下文（发送后仍会写入历史） | `0` |

3. 在 AstrBot WebUI 的 **API Keys** 页面创建一个包含 `plugin` 权限的 API Key。

## 接口调用

- **地址**：`POST /api/v1/plugins/extensions/ext_notify/notify`（复用 AstrBot Dashboard 端口，默认 `6185`）
- **鉴权**：
  - `X-API-Key: <AstrBot API Key>`（或 `Authorization: ApiKey <key>`）
  - 若配置了 `extra_token`，需同时携带 `X-Notify-Token: <extra_token>`

### 请求体

| 字段 | 类型 | 必填 | 默认值 | 说明 |
|---|---|---|---|---|
| `message` | `string` | 是 | — | 外部消息内容（非空） |
| `use_llm` | `boolean` | 否 | `true` | `true` 经当前人设与模型转述；`false` 直接发送原文 |

### 调用示例

LLM 模式（默认）：

```bash
curl -X POST http://127.0.0.1:6185/api/v1/plugins/extensions/ext_notify/notify \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <YOUR_API_KEY>" \
  -d '{"message": "实验脚本执行完成"}'
```

直接模式（含可选二次鉴权）：

```bash
curl -X POST http://127.0.0.1:6185/api/v1/plugins/extensions/ext_notify/notify \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <YOUR_API_KEY>" \
  -H "X-Notify-Token: <YOUR_EXTRA_TOKEN>" \
  -d '{"message": "备份任务失败，请检查日志", "use_llm": false}'
```

### 响应示例

成功（HTTP `200`）：

```json
{
  "status": "ok",
  "data": {
    "mode": "llm",
    "sent_message": "实验脚本已经跑完啦，记得看看结果。",
    "conversation_id": "xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx",
    "history_saved": true
  }
}
```

常见错误码：`400` 参数错误、`401`/`403` 鉴权失败、`503` 未配置目标会话/模型/平台不可用、`502` LLM 调用或消息投递失败。
