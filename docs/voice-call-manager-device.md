# 语聊呼叫设备对接 API

本文面向设备固件和语音服务开发人员。manager-api 提供内部呼叫申请接口，由 `xiaozhi-server` 一类的受信任服务调用。设备从语音服务取得呼叫编号，再通过与语聊服务建立的 MQTT 会话接收呼叫事件和媒体授权。

开启 `voice_call.enabled` 后，manager-api 会为启用意图识别的角色下发 `call_device` 工具，设备重新连接后生效。用户说“呼叫小蓝”会走语聊申请；关闭开关时，已配置的 `call_device` 继续走旧通讯录流程。

## 1. 呼叫流程

1. 主叫设备按语聊服务的设备协议完成 MQTT 连接和下行订阅。
2. 语音服务从已认证的设备会话取得本机 MAC，从用户指令提取好友称呼，然后调用 manager-api。
3. manager-api 查询主叫账号及好友当前绑定的设备。遇到同名或同音候选时，语音服务收集用户选择，再提交确认。一个目标账号走单聊，两个或以上目标账号走群聊，同一账号下的多台设备仍算一个目标账号。
4. manager-api 调用语聊服务申请呼叫。语聊服务受理后，语音服务可把 `call_id` 和 `expires_at` 交给主叫设备。
5. 被叫有效接听后，语聊服务通过 MQTT 分别向主叫和接听设备发送各自的媒体授权。响铃、接听和媒体接入遵循语聊服务的设备协议。

manager-api 的成功响应仅表示呼叫申请已受理。设备依据语聊服务的事件更新通话状态。MQTT 地址、订阅、接受或拒绝呼叫的报文及媒体接入参数由语聊服务的设备协议定义。两段后台接口的具体边界见[语聊服务后台接口](./voice-call-backend-api.md#3-后台对接边界)。

### 端到端时序

语音工具、manager-api 和主叫回执均已接入。图中 MQTT 和媒体步骤依据语聊服务契约绘制，需用实际固件与语聊服务联调。

```mermaid
sequenceDiagram
    participant C as 主叫设备
    participant X as xiaozhi-server
    participant M as manager-api
    participant F as 好友服务
    participant V as 语聊服务
    participant T as 被叫设备

    C->>X: 建立或重新连接对话 WebSocket
    X->>M: 获取设备所属角色的配置
    M-->>X: 下发 call_device（use_voice_call=true）
    C->>V: MQTT 建连并订阅下行
    T->>V: MQTT 建连并订阅下行
    C->>X: 语音指令，如「呼叫小蓝和土豆」
    X->>X: 执行 call_device，生成本次 requestId
    X->>M: POST /device/voice-call/calls/prepare<br/>requestId、senderMac、nicknames
    M->>M: 校验开关与主叫设备绑定
    opt 开关和主叫绑定校验通过
        M->>F: GET /v1/friendships（按主叫账号查询）
        F-->>M: 好友列表
        M->>M: 匹配称呼，查询好友当前绑定设备
        opt 同名或同音候选需要确认
            M-->>X: CONFIRM_REQUIRED（已匹配结果、候选）
            X-->>C: 追问用户选择
            break 用户取消或未能确认
                X-->>C: 结束本次申请
            end
            C->>X: 确认候选
            X->>M: 原 requestId 与原参数，加上确认账号和选择结果
            M->>F: 重新查询好友
            F-->>M: 当前好友列表
            M->>M: 复核主叫归属与所选候选
        end
    end

    alt 本地校验失败或没有匹配目标
        M-->>X: 返回错误或 SELECTION_CHANGED
        X-->>C: 播报原因
    else 找到当前有效目标
        M->>V: POST /v1/voice-calls<br/>原 request_id、direct/group、主叫与目标设备
        Note over M,V: 可重试失败时在本次申请内复用原请求体
        V->>V: 按请求编号去重，检查主叫就绪、好友权限及目标可达性
        alt 至少一台设备进入响铃范围
            Note over C,T: HTTP 回包和 MQTT 事件可独立到达，设备按 call_id 关联
            par 申请结果由 HTTP 返回
                V-->>M: OK（call_id、expires_at、逐目标结果）
                M-->>X: OK（call_id、expires_at）
                X-->>C: WebSocket voice_call / call_result（call_id、可选截止时间）
            and 语聊服务处理来电
                V-->>T: MQTT 来电通知（仅发给可响铃设备）
                alt 被叫在截止前有效接听
                    T->>V: MQTT 接听本次呼叫
                    V-->>C: MQTT 下发主叫媒体授权
                    V-->>T: MQTT 下发接听设备媒体授权
                    Note over C,T: 两端凭各自授权，按语聊设备协议接入媒体
                else 拒接或超时
                    Note over C,T: 各端按语聊设备协议处理状态事件
                end
            end
        else 呼叫拒绝或重试后仍未确认结果
            opt 收到语聊服务响应
                V-->>M: 拒绝或暂不可用
            end
            M-->>X: NO_REACHABLE_TARGETS、CALLER_NOT_READY 等或 COMMIT_UNCERTAIN
            X-->>C: 播报原因或提示结果待确认
        end
    end
```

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

语音服务通过现有设备 WebSocket 下发受理回执。成功响应可对应部分设备进入响铃范围，设备以语聊服务后续事件为准。

```json
{
  "type": "voice_call",
  "action": "call_result",
  "session_id": "session-001",
  "code": "OK",
  "data": {
    "call_id": "call_a001",
    "expires_at": "2026-12-14T10:00:30+08:00"
  }
}
```

`session_id` 为当前 WebSocket 会话编号，会话没有编号时省略。重名确认和业务错误由语音服务播报。MQTT 连接与媒体授权使用语聊服务自己的协议。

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
| `SERVICE_DISABLED` / `CONFIG_ERROR` / `UNAUTHORIZED` | 由后台检查语聊开关、服务地址和服务凭据。这里的 `UNAUTHORIZED` 是内层字符串业务码 |
| `UPSTREAM_NOT_FOUND` | 语聊服务入口返回 404，检查服务根地址和反向代理的路由 |

manager-api 在同一次调用中重试语聊服务时会复用同一请求体。语音服务跨 HTTP 请求重试时应保持相同参数，manager-api 会重新查询当前好友、设备和昵称。若提交内容发生变化，同一编号可能收到 `REQUEST_CONFLICT`。只有用户重新拨号时才生成新编号。

## 6. 联调配置

在智控台参数管理配置 `voice_call.base_url` 和 `voice_call.token`，再开启 `voice_call.enabled`。单次 HTTP 请求的超时参数为 `voice_call.timeout_ms`，默认 5000 毫秒。好友查询沿用 `voice_message.*` 配置。

排查设备播报的服务错误时，可用语音服务日志里的 `requestId` 查找 manager-api 日志中的 `voice_call` 记录。配置错误会记录原因，上游失败会记录 HTTP 状态和业务码，传输失败会记录异常类型。配置 `voice_call.base_url` 时填写服务根地址，例如 `https://call.example.com` 或内网的 `http://192.168.1.20:8080`，manager-api 会拼接 `/v1/voice-calls`。

联调时核对主叫已完成 MQTT 下行订阅、重名确认前未创建呼叫、成功响应只提供呼叫关联字段，以及被叫接听后两端分别通过 MQTT 收到媒体授权。

## 7. 链路核对结果

| 环节 | 当前实现与联调缺口 |
| --- | --- |
| 语音发起和确认 | 启用语聊时，`call_device` 支持单人或多人称呼，通过新接口申请。需要确认时沿用原编号，使用用户选择提交二次请求。 |
| 主叫收到呼叫编号 | 语音服务下发 `voice_call / call_result`。固件需按 `call_id` 处理 WebSocket 回执和 MQTT 事件的到达顺序，重复回执沿用原截止时间。 |
| 好友与设备归属 | manager-api 从留言业务服务读取好友列表，从本地查询设备绑定，语聊服务随后再做好友权限检查。新旧两端都需要识别同一账号 ID 和好友关系，联调应覆盖解绑、删除好友与部分设备离线。 |
| 弱网与限流 | manager-api 在一次内部 HTTP 调用中复用已经生成的语聊请求体，并按上游 `Retry-After` 安排预算内的重试。当前内部响应只保留业务码，语音服务拿不到上游等待秒数。跨请求重试会重新解析设备与昵称，载荷变化时同一编号可能冲突。 |
| MQTT 和媒体接入 | 本仓库中的后台契约给出了授权下发边界。固件仍需以语聊服务的设备协议核对订阅、来电、接听、终态事件和媒体授权字段，才能完成实机联调。 |
