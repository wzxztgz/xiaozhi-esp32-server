# 语聊服务后台接口

业务版本：`1.0.0`。面向设备后台开发人员。设备 MQTT 与媒体接入见[设备端接口](device-api.md)。

## 1. 接口目录

| 接口 | 方向 | 用途 |
| --- | --- | --- |
| [`POST /v1/voice-calls`](#2-申请呼叫) | 设备后台 → 语聊服务 | 发起一对一或群聊呼叫 |

时间均为 RFC 3339 带时区格式，示例地址、凭据和编号均为占位值。

### 1.1 HTTP(S) 报文约定

- 发起呼叫使用 POST，请求头为 `Authorization: Bearer <后台凭据>` 和 `Content-Type: application/json`，正文为 UTF-8 JSON。公网部署使用 HTTPS，内网部署支持 HTTP。后台凭据不转交设备。
- `version` 可省略，默认且仅支持字符串 `"1.0.0"`。`request_id` 由设备后台生成，长 1～80 个字符，只允许 ASCII 字母、数字、`.`、`_`、`-`。
- 账号 ID 为 1～80 个 UTF-8 字节、不含控制字符，不自动裁剪。MAC 为六组冒号分隔的十六进制字节，去首尾空白后转大写。昵称为 1～24 个 Unicode 码点，不全为空白、不含控制字符。必填字段不允许省略或传 `null`。
- 发起接口响应必含 `version`、`request_id`、`code`、`message`、`data`，不含 `error`。`version` 返回实际处理版本，无法识别请求版本时用 `"1.0.0"`；能解析编号时原样回显，否则 `request_id` 为空字符串。成功为 HTTP `200`、`code=OK`。没有业务数据时 `data=null`；按 `code` 处理，`message` 只供展示。

## 2. 申请呼叫

`POST /v1/voice-calls`。部分目标可响铃时受理；没有任何可响铃目标时立即返回失败，不为离线设备保留呼叫。

| 字段 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备后台 | 默认且仅支持 `"1.0.0"` |
| `request_id` | string | 是 | 设备后台 | 呼叫申请编号，重试须沿用原编号和内容 |
| `mode` | string | 是 | 设备后台 | `direct`：一个被叫账号，可有多个指定 MAC；`group`：两个或以上被叫账号 |
| `account_id` | string | 是 | 设备后台 | 主叫设备所属账号，由后台确认 |
| `mac` | string | 是 | 设备后台 | 实际发起通话的设备 MAC |
| `nickname` | string | 是 | 设备后台 | 主叫来电展示昵称快照 |
| `targets` | array<object> | 是 | 设备后台 | 指定设备清单，建议 1～50 项，去重前检查；不是媒体房间容量 |
| `targets[].account_id`、`targets[].mac` | string | 每项必填 | 设备后台 | 被叫账号和指定设备 MAC，由后台确认归属 |
| `targets[].nickname` | string | 每项必填 | 设备后台 | 被叫展示昵称快照，同一账号多台设备须一致 |

按规范化的 `(account_id, mac)` 去重，保留首次顺序；同一 MAC 不得对应多个账号。未知字段、重复 JSON 键、类型错误或参数不合法时整次拒绝。语聊服务不反查设备归属、不按账号扩展设备；按被叫账号检查好友权限。主叫须已订阅语聊下行且未占用其他呼叫，才能接收后续状态事件。

**请求示例**

```json
{
  "version": "1.0.0",
  "request_id": "call-001",
  "mode": "group",
  "account_id": "account-a",
  "mac": "02:00:00:00:00:01",
  "nickname": "小星",
  "targets": [
    {"account_id": "account-b", "mac": "02:00:00:00:00:02", "nickname": "小蓝"},
    {"account_id": "account-c", "mac": "02:00:00:00:00:03", "nickname": "小雨"}
  ]
}
```

**响应示例：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "call-001",
  "code": "OK",
  "message": "已发起群聊，正在等待接听。",
  "data": {
    "call_id": "call_a001",
    "state": "ringing",
    "expires_at": "2026-12-08T10:00:30+08:00",
    "results": [
      {"account_id": "account-b", "mac": "02:00:00:00:00:02", "code": "OK", "message": "正在呼叫。"},
      {"account_id": "account-c", "mac": "02:00:00:00:00:03", "code": "TARGET_OFFLINE", "message": "设备暂不可达。"}
    ]
  }
}
```

| `data` 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `call_id` | string | 成功必返 | 语聊服务 | 本次呼叫编号，后台把该编号交给主叫，协议不在本文规定 |
| `state` | string | 成功必返 | 语聊服务 | `ringing`，仅表示申请受理时的结果 |
| `expires_at` | string | 成功必返 | 语聊服务 | 原邀请截止时间，按发起时间加响铃时长计算，默认 30 秒、可配置；重试不延长 |
| `results` | array<object> | 成功或无可响铃目标时 | 语聊服务 | 每个去重后目标的初始结果，含 `account_id`、`mac`、`code`、`message` |

`200 / OK` 不代表设备已收到来电或接通，不携带媒体授权。逐目标 `OK` 表示已进入响铃范围；`TARGET_OFFLINE` 表示发起时离线或下行未就绪，只有**发起时已判定离线**的设备满足流程条件才可补邀。`TARGET_BUSY`、`SELF`、`NOT_FRIENDS`、`PEER_REMOVED` 分别表示设备占用、呼叫自己、非好友、对方已解除关系，不予响铃。群聊展示名单不反映这些状态。

| HTTP | `code` | 含义与处理 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | 检查版本及主叫、目标参数，修正后重新申请 |
| 401 | `UNAUTHORIZED` | 核实设备后台调用凭据 |
| 409 | `CALLER_NOT_READY` / `CALLER_BUSY` | 主叫未订阅就绪或已有呼叫；就绪或空闲后再发起新呼叫 |
| 409 | `REQUEST_CONFLICT` | 原编号已用于不同内容，不修改原请求 |
| 413 / 415 | `REQUEST_TOO_LARGE` / `UNSUPPORTED_CONTENT_TYPE` | 检查 JSON 正文大小与 `Content-Type` |
| 422 | `NO_REACHABLE_TARGETS` | 没有可响铃的设备，查看 `data.results`；不创建呼叫 |
| 429 | `RATE_LIMITED` | 按 `Retry-After` 指定的秒数等待，再按原请求重试 |
| 500 | `INTERNAL` | 已确认未提交的服务端错误 |
| 503 | `COMMIT_UNCERTAIN` / `SERVICE_UNAVAILABLE` | 分别表示提交结果不明或暂不可受理；保留原编号和参数重试，不换编号重拨 |

去重范围为稳定后台调用方与 `request_id`，和好友变更、留言申请分开。同一请求重试返回已记录的首次处理结果，不重新响铃；重拨才使用新编号。首次结果不是实时状态，也不会给已结束的呼叫续期。去重默认保留 30 天，可配置；后台重试窗口须短于保留期。后台只在响应丢失、网络故障、限流或返回 `503` 等未取得确定结果的情况下沿用原请求重试；收到明确业务拒绝后不自动重拨。

## 3. 后台对接边界

设备后台发起呼叫后把 `call_id` 交给主叫，用于关联本次呼叫；主叫需要显示倒计时时，后台可以一并转交响铃截止时间 `expires_at`。被叫有效接听后，语聊服务通过 MQTT 分别向主叫和接听设备发送各自的媒体授权。后台不接收或转交媒体密钥，不提供授权回调地址，也不配置反向回调凭据。
