# 语聊呼叫设备对接 API

本文面向设备固件和语音服务开发人员。manager-api 提供内部呼叫申请接口，由 `xiaozhi-server` 一类的受信任服务调用。设备从语音服务取得呼叫编号，再通过与语聊服务建立的 MQTT 会话接收呼叫事件和媒体授权。

当前仓库已实现 manager-api 接口。现有 `call_device` 工具仍使用旧通讯录接口。下文的设备下行字段用于新链路联调，设备与语音服务之间的消息类型、动作名和会话字段由两端约定。

## 1. 呼叫流程

1. 主叫设备按语聊服务的设备协议完成 MQTT 连接和下行订阅。
2. 语音服务从已认证的设备会话取得本机 MAC，从用户指令提取好友称呼，然后调用 manager-api。
3. manager-api 查询主叫账号及好友当前绑定的设备。遇到同名或同音候选时，语音服务收集用户选择，再提交确认。一个目标账号走单聊，两个或以上目标账号走群聊，同一账号下的多台设备仍算一个目标账号。
4. manager-api 调用语聊服务申请呼叫。语聊服务受理后，语音服务可把 `call_id` 和 `expires_at` 交给主叫设备。
5. 被叫有效接听后，语聊服务通过 MQTT 分别向主叫和接听设备发送各自的媒体授权。响铃、接听和媒体接入遵循语聊服务的设备协议。

manager-api 的成功响应仅表示呼叫申请已受理。设备依据语聊服务的事件更新通话状态。MQTT 地址、订阅、接受或拒绝呼叫的报文及媒体接入参数由语聊服务的设备协议定义。两段后台接口的具体边界见[语聊服务后台接口](./voice-call-backend-api.md#3-后台对接边界)。

## 2. 申请呼叫

`POST /device/voice-call/calls/prepare`。默认应用上下文为 `/xiaozhi`，直连完整路径为 `/xiaozhi/device/voice-call/calls/prepare`。

```http
POST /xiaozhi/device/voice-call/calls/prepare
Authorization: Bearer <server.secret>
Content-Type: application/json
```

`server.secret` 由语音服务保管。manager-api 调用语聊服务时使用独立的 `voice_call.token`。设备接入 MQTT 使用语聊服务提供的设备身份与授权。

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `requestId` | string | 是 | 语音服务为一次呼叫生成的唯一编号，长度 1–80，仅允许 ASCII 字母、数字及 `.`、`_`、`-` |
| `senderMac` | string | 是 | 主叫设备 MAC，从已认证的设备会话取得，推荐使用大写冒号格式 |
| `nicknames` | string[] | 是 | 用户口述的好友称呼列表，至少一项。manager-api 会清理空白和重复项 |
| `confirmedSenderAccountId` | string | 确认时必填 | 待确认响应中的 `senderAccountId` |
| `selectedAccounts` | object | 确认时必填 | 称呼到账号 ID 的映射，键覆盖全部清理后的原称呼，未匹配项使用空字符串 |

首次申请示例

```json
{
  "requestId": "call-001",
  "senderMac": "02:00:00:00:00:01",
  "nicknames": ["小蓝", "土豆"]
}
```

响应使用 manager-api 的 `Result` 封装。先检查外层数字 `code`，再读取业务码 `data.code`。外层 `code=0` 表示请求进入业务处理。鉴权失败由外层返回 `code=401`，请求校验失败也通过外层错误返回，调用方应读取 JSON 业务封装。

## 3. 重名确认

`data.code=CONFIRM_REQUIRED` 时本次尚未申请呼叫。确认信息位于 `data.data`，供语音服务生成确认提示。

```json
{
  "code": 0,
  "msg": "success",
  "data": {
    "code": "CONFIRM_REQUIRED",
    "message": "请确认要操作的好友。",
    "shouldBroadcast": true,
    "data": {
      "senderAccountId": "10",
      "resolved": {"土豆": "30"},
      "choices": {
        "小蓝": [
          {"accountId": "20", "nickname": "小蓝", "phoneSuffix": "0123"},
          {"accountId": "21", "nickname": "小兰", "phoneSuffix": "4567"}
        ]
      }
    }
  }
}
```

`resolved` 包含已唯一匹配的称呼和未找到的称呼，未找到时值为空字符串。`choices` 每个候选提供账号、展示称呼和手机号后四位。手机号尾号缺失时为空字符串。

用户确认后，向同一接口提交原 `requestId`、`senderMac`、`nicknames`，把 `resolved` 与用户所选候选合并为 `selectedAccounts`。manager-api 会重新核对当前设备归属和候选好友。

```json
{
  "requestId": "call-001",
  "senderMac": "02:00:00:00:00:01",
  "nicknames": ["小蓝", "土豆"],
  "confirmedSenderAccountId": "10",
  "selectedAccounts": {"小蓝": "20", "土豆": "30"}
}
```

## 4. 成功响应和设备下行字段

```json
{
  "code": 0,
  "msg": "success",
  "data": {
    "code": "OK",
    "message": "已发起群聊，正在等待接听。",
    "shouldBroadcast": true,
    "data": {
      "call_id": "call_a001",
      "expires_at": "2026-12-14T10:00:30+08:00"
    }
  }
}
```

| 字段 | 传给设备 | 用途 |
| --- | --- | --- |
| `call_id` | 是 | 语聊服务生成的呼叫编号，用于关联本次呼叫及其后续事件 |
| `expires_at` | 可选 | 带时区的 RFC 3339 响铃截止时间。需要显示倒计时时转交给主叫设备 |
| `message` | 可用于提示 | `shouldBroadcast=true` 时，语音服务可通过 TTS 播报 |

成功响应可对应部分设备进入响铃范围。设备以语聊服务后续事件为准。设备侧联调只需约定如何接收上述业务字段，MQTT 连接与媒体授权使用语聊服务自己的协议。

## 5. 业务结果与重试

| `data.code` | 含义与处理 |
| --- | --- |
| `OK` | 呼叫受理，转交 `call_id`，等待语聊服务后续事件 |
| `CONFIRM_REQUIRED` | 等待用户选定重名候选，沿用原申请编号提交确认 |
| `SELECTION_CHANGED` | 主叫绑定或候选已变化，重新发起匹配 |
| `BAD_REQUEST` / `SENDER_UNBOUND` | 检查主叫 MAC、称呼或设备绑定状态 |
| `NO_FRIENDS` / `NO_MATCHED_TARGETS` | 当前无好友，或匹配到的好友没有可用绑定设备 |
| `TOO_MANY_TARGETS` | 目标设备超过 50 台，缩小呼叫范围 |
| `CALLER_NOT_READY` / `CALLER_BUSY` | 等待语聊 MQTT 下行订阅就绪或设备空闲，再发起新呼叫 |
| `NO_REACHABLE_TARGETS` | 无可响铃设备。`data.data.results[]` 可供语音服务诊断，包含 `account_id`、`mac`、`code`、`message` |
| `REQUEST_CONFLICT` | 原编号已用于不同的提交内容，停止自动重试 |
| `COMMIT_UNCERTAIN` / `SERVICE_UNAVAILABLE` / `RATE_LIMITED` | 结果未确认、服务暂不可用或限流。重试同一申请时沿用原编号和请求 |
| `SERVICE_DISABLED` / `CONFIG_ERROR` / `UNAUTHORIZED` | 由后台检查语聊开关、HTTPS 地址和服务凭据。这里的 `UNAUTHORIZED` 是内层字符串业务码 |

manager-api 在同一次调用中重试语聊服务时会复用同一请求体。语音服务跨 HTTP 请求重试时应保持相同参数，manager-api 会重新查询当前好友、设备和昵称。若提交内容发生变化，同一编号可能收到 `REQUEST_CONFLICT`。只有用户重新拨号时才生成新编号。

## 6. 联调配置

在智控台参数管理配置 `voice_call.base_url` 和 `voice_call.token`，再开启 `voice_call.enabled`。单次 HTTP 请求的超时参数为 `voice_call.timeout_ms`，默认 5000 毫秒。好友查询沿用 `voice_message.*` 配置。

联调时核对主叫已完成 MQTT 下行订阅、重名确认前未创建呼叫、成功响应只提供呼叫关联字段，以及被叫接听后两端分别通过 MQTT 收到媒体授权。
