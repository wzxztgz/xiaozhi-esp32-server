# 设备端接口文档

业务版本：1.0.0，更新于 2026-12-02。面向设备固件及设备接入开发人员。本地运行方式见[本地开发](local-development.md)，未进行公网及真机验收。

本文仅定义设备直接对接本服务的 MQTT 和音频 HTTP 接口。服务端只原样保存、原样提供音频文件，不解析文件内的编码或包边界。

“来源”单独列出，仅使用“设备端”和“留言业务服务”，说明字段由哪一方提供。留言业务服务指本文被调用的服务；生成、回显、取自已有资料或由设备后台服务转交等具体方式写在说明列。

## 1. 接口目录

| 场景 | 接口 | 方向 |
| --- | --- | --- |
| 发送留言 | [上传音频](#6-put-上传音频) | 设备 HTTP PUT |
| 接收留言 | [接收留言提醒](#41-接收留言提醒) | 服务端 MQTT 通知 |
| 接收留言 | [申请收听地址](#42-申请收听地址) | 设备 MQTT 请求 |
| 接收留言 | [下载音频](#7-get-下载音频) | 设备 HTTP GET |

**发送留言不需要连接本服务 MQTT。** 接收侧不提供留言列表查询、状态同步或忙闲上报，不要求播放完成上报。设备不维护本地收件箱，但需要保留本次操作的留言 ID 与请求关联上下文。

示例域名、token 和 ID 均为占位值；实际接入配置由部署方提供。

## 2. MQTT 接入步骤

本节只说明设备如何连接、向哪里发送请求，以及怎样完成一次收听。具体参数、响应和错误处理见对应接口。

### 2.1 配置连接

设备使用部署方提供的地址连接 MQTT。在隔离联调中，接收留言只使用设备自报的规范 MAC，不传 `account_id`，不要求先同步设备资料。

| 连接参数 | 类型 | 是否必须 | 来源 | 含义与填写方式 |
| --- | --- | --- | --- | --- |
| 主机 / 端口 | string / integer | 是 | 留言业务服务 | 部署时提供 MQTT 地址和端口，不从音频 URL 推导 |
| Client ID | string | 是 | 设备端 | 从本机资料取得 MAC，统一大写冒号格式，例如 `02:00:00:00:00:02`；用于连接绑定和 Topic 路由 |
| Username / Password | string | 隔离联调不填 | 留言业务服务 | 正式鉴权及凭据提供方式待独立定义；当前仅限受控隔离联调，不能照搬空凭据开放公网或自行生成密码 |
| Clean Session | boolean | 是，固定 true | 设备端 | 不积压离线通知；上线只补发本设备尚未提醒的有效未听留言，已提醒过的重连不补发 |
| Will | 不适用 | 不设置 | 设备端 | 按约定不设置，不通过遗嘱消息上报设备业务状态 |
| Keep Alive | integer，秒 | 是，建议 30 | 设备端 | 设置 MQTT 连接保活参数，不是留言或音频处理超时 |
| TLS | 连接配置 | 公网必须 | 设备端 | 按留言业务服务部署时提供的证书要求配置并验证服务器证书；TLS 本身不证明 MAC 所有权 |

一个 MAC 一路业务 MQTT；同 MAC 新连接接管旧连接，旧连接停止业务权限。

服务重启或网络断开后，设备重新连接并订阅自己的 events Topic，等待 SUBACK 后再发起新的业务请求；不自动重放断线前的业务操作。重连不会重置已使用的留言提醒机会。

仅凭 MAC 连接无法防止冒充；正式设备鉴权尚未确定，当前配置仅用于隔离联调，不可直接开放公网。

MQTT 使用 3.1.1。当前命令 JSON 最大 49,152 字节，MQTT 包最大 65,536 字节，每连接发布上限为每秒 50 条；超限或格式无法解析时可能没有业务回执。

### 2.2 订阅通知、发送请求

Topic 是 MQTT 的收发地址。每台设备只使用自己 MAC 对应的两个 Topic：

| 用途 | Topic | 设备要做什么 |
| --- | --- | --- |
| 接收通知和请求结果 | `voice/devices/{MAC}/events` | 连接后先订阅，收到订阅成功回执 SUBACK 后再发送业务请求 |
| 发送收听申请 | `voice/devices/{MAC}/commands` | 发布 `message.play` 请求；完整 JSON 见 [4.2 节](#42-申请收听地址) |

`{MAC}` 替换为本设备 MAC，与 Client ID 一致，使用大写冒号格式，不做 URL 编码。不允许访问其他设备 Topic 或使用通配订阅。

收发均使用 QoS 1、Retain=false，配置在 MQTT 层，不放进 JSON。协议栈的 PUBACK 不代表业务成功或已播报，设备无需额外回传收到确认。

请求的 `version` 为业务接口版本，默认 `"1.0.0"`，建议显式填写；当前仅支持该值。null、类型错误或不支持版本返回 `BAD_REQUEST`。重试保持原版本和参数。

订阅就绪后，服务端仅补发发给本设备、尚未提醒的有效未听留言；同一条留言只尝试提醒一次，已提醒过的断线重连、重复订阅也不补发。解绑撤销旧会话及授权，旧留言不恢复。

### 2.3 一次完整收听示例

以设备 MAC `02:00:00:00:00:02` 为例：

```text
1. 设备连接 MQTT，Client ID = 02:00:00:00:00:02
2. 设备订阅 voice/devices/02:00:00:00:00:02/events，等待 SUBACK
3. 服务端通过该 events Topic 发送 message.available
   提醒中包含 message_id = msg_b_001，设备自行决定是否及何时播报
4. 用户确认收听，由设备侧 MCP 确认本次要听的留言
5. 设备向 voice/devices/02:00:00:00:00:02/commands 发布 message.play
   request_id = play-001，data.message_id = msg_b_001
6. 服务端通过同一 events Topic 返回 command.result
   request_id = play-001；成功时 data.download 包含下载地址和凭据
7. 设备使用下载地址和凭据通过 HTTPS GET 下载音频，自行播放
   不需要回传收到通知、下载完成或播放完成
```

其中三个编号不要混用：

| 编号 | 来源 | 用途 |
| --- | --- | --- |
| `message_id` | 留言业务服务 | 生成留言编号，从提醒原样取出，确定要听哪一条 |
| `request_id` | 设备端 | 自行生成本次收听请求编号；留言业务服务原样返回，用于匹配请求和结果 |
| `event_id` | 留言业务服务 | 生成 MQTT 回执或通知编号，设备端用于去重，不需要回复确认 |

失败处理和请求恢复见 [4.2 节](#42-申请收听地址)，音频下载见[第 7 节](#7-get-下载音频)。发送设备只上传文件时不需要连接 MQTT。

### 2.4 MQTT 公共消息字段

设备请求使用 `version`、`request_id`、`type`、`data`，完整示例及参数见 [4.2.1 节](#421-请求示例与参数)。

服务端通知及请求回执使用以下外层字段；各接口分别说明自己的 `data`。主动通知不带 `request_id`。

| 字段 | 类型 | 返回条件 | 来源 | 含义与用途 |
| --- | --- | --- | --- | --- |
| `version` | string | 必返 | 留言业务服务 | 返回实际处理的业务版本，当前为 `"1.0.0"`；不支持版本的错误也按该格式返回 |
| `event_id` | string | 必返 | 留言业务服务 | 生成事件编号，用于去重，不代替 message_id |
| `request_id` | string | 命令回执必返；主动通知不传 | 留言业务服务 | 回显设备端请求编号，用于匹配结果；无法解析请求编号时可能无可匹配回执 |
| `type` | string | 必返 | 留言业务服务 | 收听回执为 `command.result`；留言提醒为 `message.available` |
| `code` | string | 必返 | 留言业务服务 | 生成业务码，OK 表示请求成功，不代表音频已下载或播放 |
| `message` | string | 必返 | 留言业务服务 | 生成完整中文反馈，供展示，不解析文字判断结果 |
| `data` | object 或 null | 必返 | 留言业务服务 | 组装业务结果，具体字段见对应接口 |
| `error` | object 或 null | 必返 | 留言业务服务 | 成功为 null；错误时包含补充数据 details，按 code 判断原因 |
| `error.details` | object | error 非 null 时必返 | 留言业务服务 | 返回错误补充信息，无内容为 `{}`；具体字段见 5.1 节 |

message_id、event_id、batch_id 由服务端生成，最长 128 字节，原样使用，不自行解析。时间为 RFC 3339 带时区格式，可含小数秒。“必返”表示字段始终存在，可为 null 不等于可省略；表格中的点分路径表示嵌套字段。

## 3. 对接范围

设备 MQTT 只处理留言提醒与收听。好友操作及其结果只在留言业务服务与设备后台服务之间交互，不通过本文接口。

## 4. 留言提醒与收听

### 4.1 接收留言提醒

事件：`message.available`。

新留言成功投递时由服务端发送；设备订阅就绪时，只补发本设备尚未提醒的留言。只含当前账号有权访问、有效且未听的留言；同一条留言每设备只尝试提醒一次，不周期提醒，不要求设备主动查询。

每条留言只发给一台指定设备。同账号其他设备不能接收或收听这条留言。解绑后旧留言失效，不转给其他设备。设备只按 `message_id` 申请收听。

服务端通过本设备 events Topic 主动通知，无设备请求参数。设备按 type=`message.available` 识别本事件，通知 `data`：

| 字段 | 类型 | 返回条件 | 来源 | 含义与使用方式 |
| --- | --- | --- | --- | --- |
| `count` | integer | 必返 | 留言业务服务 | 计算本条 messages 的项数，不是账号全部未听数量，也不授予下载权限 |
| `messages` | array<object> | 必返 | 留言业务服务 | 组装本条提醒的留言，1～50 条；每项必须单独关联其身份和 ID |
| `messages[].message_id` | string | 每项必返 | 留言业务服务 | 生成并保存的留言标识；用户确认收听后原样用于 message.play |
| `messages[].receiver_mac` | string | 每项必返 | 留言业务服务 | 本条留言指定接收、收听设备的规范 MAC |
| `messages[].sender` | object | 每项必返 | 留言业务服务 | 从留言记录取得发送身份和当时昵称，不通过同名合并身份 |
| `messages[].sender.account_id` | string | 每项必返 | 留言业务服务 | 返回留言保存的实际发送账号，用于区分同名发送人 |
| `messages[].sender.mac` | string | 每项必返 | 留言业务服务 | 返回留言保存的当时实际发送设备 MAC，不代表当前仍归同一账号 |
| `messages[].sender.sender_nickname` | string | 每项必返 | 留言业务服务 | 返回设备后台服务提交并保存的发送时昵称快照，1～24 个 Unicode 码点；仅展示，不作身份或权限依据 |
| `messages[].saved_at` | string | 每项必返 | 留言业务服务 | 记录成功保存并投递的时间，用于排序和区分多条留言 |
| `messages[].expires_at` | string | 每项必返 | 留言业务服务 | 计算生成提醒时的留言到期时间，不是音频 URL 有效期；后续申请仍需检查 |
| `messages[].size_bytes` | integer | 每项必返 | 留言业务服务 | 返回整份音频文件总字节数，不是时长或包数 |

```json
{
  "version": "1.0.0",
  "event_id": "evt_available_001",
  "type": "message.available",
  "code": "OK",
  "message": "你有来自小星的2条留言，是否收听？",
  "data": {
    "count": 2,
    "messages": [
      {
        "message_id": "msg_b_001",
        "receiver_mac": "02:00:00:00:00:02",
        "sender": {
          "account_id": "account-a",
          "mac": "02:00:00:00:00:01",
          "sender_nickname": "小星"
        },
        "saved_at": "2026-11-29T10:00:37+08:00",
        "expires_at": "2026-12-29T10:00:37+08:00",
        "size_bytes": 96000
      },
      {
        "message_id": "msg_b_002",
        "receiver_mac": "02:00:00:00:00:02",
        "sender": {
          "account_id": "account-a",
          "mac": "02:00:00:00:00:01",
          "sender_nickname": "小星"
        },
        "saved_at": "2026-11-29T10:02:00+08:00",
        "expires_at": "2026-12-29T10:02:00+08:00",
        "size_bytes": 110000
      }
    ]
  },
  "error": null
}
```

**收到后怎么处理**

| 步骤 | 设备处理 |
| --- | --- |
| 收到提醒 | 保留本次交互中每条 message_id、发送账号和昵称快照的对应关系；不需要回复确认或维护本地收件箱 |
| 决定播报 | 由设备决定是否、何时播报服务端完整 message；收到或播报都不标记已听 |
| 用户确认 | 由设备侧 MCP 确定具体留言 ID；不能只按昵称匹配，同名发送人可能不是同一账号 |
| 申请收听 | 按 4.2 节传一个 message_id；多条留言逐条申请，不预取全部地址或自动切换用户未确认的对象 |
| 收到传输层重复消息 | 同一事件的 MQTT 重投保持 event_id；按 event_id 去重，结合 message_id 和当前交互避免重复播报，不要求服务端再次提醒 |

**一条通知能包含多少留言**

多人留言可合并，单条通知最多 50 项，按保存时间升序、同时间按 message_id 排序；超出条数或消息大小上限时拆成多条通知。没有分页或列表查询接口。

提醒不带音频 URL/token 或 duration_ms；音频地址须另行申请，服务端不解析真实时长。昵称是发送时快照，后续改名不修改历史记录。

**重连和旧提醒**

新留言成功投递后，只向已订阅就绪的目标设备尝试提醒一次，不按忙闲延迟。后台指定同账号多台设备时，各设备的留言分别提醒，不等待其他设备确认。设备上线或重连、订阅就绪后，只补发发给本设备、尚未提醒且仍有效未听的留言。

同一条留言，每台设备只有一次业务提醒机会。离线且尚未提醒的设备上线后补发一次；已提醒过的设备即使一直未听，断线重连、重启或重复订阅也不补发，不设定时重复提醒。服务端发送前持久化记录一次机会，之后发布失败或断开也不业务重试；不保证设备实际收到或播报，MQTT 传输层重投仍需去重。

A、B 分别收到发给自己的留言，互不等待。A 取得收听地址只标记自己的那条留言已听，不影响 B。已发出的提醒不撤回；丢失本次交互上下文后，不通过重连或等待再次提醒找回留言 ID。

### 4.2 申请收听地址

命令：`message.play`。

用户确认收听后，设备向自己的 commands Topic 发送以下完整 JSON。服务端校验连接的 MAC 是否匹配留言的目标 MAC，不接受设备指定接收账号、发送人昵称或“自动下一条”。

#### 4.2.1 请求示例与参数

```json
{
  "version": "1.0.0",
  "request_id": "play-001",
  "type": "message.play",
  "data": {
    "message_id": "msg_b_001"
  }
}
```

| 请求字段 | 类型 | 必填 | 来源 | 含义与填写方式 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备端 | 选择业务版本，默认 `"1.0.0"`；当前仅支持该值，不接受 null 或数字，重试不得换版本 |
| `request_id` | string | 是 | 设备端 | 自行生成，1～80 个 ASCII 字母、数字、`.`、`-`、`_`；每次尝试使用新编号匹配响应，不作为服务端持久化去重键，不保证恢复原地址 |
| `type` | string | 是 | 设备端 | 按约定填写固定值 `message.play` |
| `data` | object | 是 | 设备端 | 组装请求参数，只含下表中的 message_id，不可省略或为 null |

| data 参数 | 类型 | 必填 | 来源 | 含义与填写方式 |
| --- | --- | --- | --- | --- |
| `message_id` | string | 是 | 留言业务服务 | 从 message.available 提醒取出用户已确认的那条 ID；每次只传一个，不自行生成，不传数组、昵称、发送账号或自动下一条标志 |

必填字段不可省略或为 null。JSON 使用 UTF-8，拒绝重复键、未知请求字段和错误类型；响应新增字段可忽略。设备身份取自已认证连接的 MAC，不由正文声明；账号取自留言记录。

#### 4.2.2 成功响应

服务端通过本设备 events Topic 返回。收到 `type=command.result` 后，用 `request_id` 匹配当前尝试；仅在 `code=OK` 且 `data.message_id` 与请求一致时使用下载授权。每次尝试仅处理首个结果；忽略已放弃尝试的迟到结果及重复回执，不重复发起 GET。

```json
{
  "version": "1.0.0",
  "event_id": "evt_play_result_001",
  "request_id": "play-001",
  "type": "command.result",
  "code": "OK",
  "message": "已获取留言下载地址。",
  "data": {
    "message_id": "msg_b_001",
    "played": true,
    "first_issued_at": "2026-11-29T10:05:00+08:00",
    "message_expires_at": "2026-12-06T10:05:00+08:00",
    "download": {
      "method": "GET",
      "url": "https://voice.example.com/v1/audio/messages/msg_b_001",
      "token": "example-download-token",
      "expires_at": "2026-11-29T10:06:00+08:00",
      "valid_for_seconds": 60,
      "transfer_timeout_seconds": 60,
      "size_bytes": 96000,
      "content_type": "application/octet-stream"
    }
  },
  "error": null
}
```

**成功 data 字段**

外层字段见 [2.4 节](#24-mqtt-公共消息字段)。

| 字段 | 类型 | 返回条件 | 来源 | 含义与使用方式 |
| --- | --- | --- | --- | --- |
| `message_id` | string | 必返 | 留言业务服务 | 回显本次授权的留言 ID，核对与请求一致 |
| `played` | boolean | 必返 | 留言业务服务 | 本条留言的已听标记，成功签发即 true，不代表实际下载或播放完成 |
| `first_issued_at` | string | 必返 | 留言业务服务 | 记录第一次签发地址的时刻，重听不更新 |
| `message_expires_at` | string | 必返 | 留言业务服务 | 返回当前留言到期时间，与下载凭据到期时间不同 |
| `download` | object | 必返 | 留言业务服务 | 签发本设备本次单次下载授权，不广播或跨设备复用 |
| `download.method` | string | 必返 | 留言业务服务 | 指定固定方法 GET |
| `download.url` | string | 必返 | 留言业务服务 | 签发本次完整下载 URL，直接使用，不从 message_id 自行拼接 |
| `download.token` | string | 必返 | 留言业务服务 | 签发不透明单次下载凭据，放 GET 的 Authorization，不能用于上传或其他留言 |
| `download.expires_at` | string | 必返 | 留言业务服务 | 计算最晚开始本次 GET 的时刻，合法 GET 开始后不因该时刻到达而截断 |
| `download.valid_for_seconds` | integer | 必返 | 留言业务服务 | 返回签发后的开始使用窗口，默认 60 秒；不是收到消息后的剩余秒数 |
| `download.transfer_timeout_seconds` | integer | 必返 | 留言业务服务 | 返回合法 GET 受理后总传输时限，默认 60 秒；不按每次写数据刷新 |
| `download.size_bytes` | integer | 必返 | 留言业务服务 | 返回完整原文件的预期字节数，供核对下载完整性 |
| `download.content_type` | string | 必返 | 留言业务服务 | 指定固定值 application/octet-stream，不表示已验证编码或可播放性 |

两个时限分别计算、可配置，以本次 download 返回值为准，不在设备中硬编码。凭据和结果仅回原设备，不广播给同账号其他设备。

下载开始窗口与传输时限在该次签发时固定，配置变化不缩短已经签发的合法资格；留言到期、好友权限撤销和设备换主仍可使其提前失效。

成功签发即标记已听；无权限或被占用时不会因此标记已听。签发成功但回执丢失，不撤销已听标记，也不恢复原回执，按 4.2.4 节重新申请。

#### 4.2.3 错误与处理

错误仍通过 events Topic 返回 command.result，不带 HTTP 状态。例如这条留言正在被占用：

```json
{
  "version": "1.0.0",
  "event_id": "evt_play_busy_001",
  "request_id": "play-002",
  "type": "command.result",
  "code": "MESSAGE_BUSY",
  "message": "这条留言暂被占用，请稍后再试。",
  "data": null,
  "error": {
    "details": {
      "message_id": "msg_b_001"
    }
  }
}
```

| code | 场景 | 结果与设备处理 |
| --- | --- | --- |
| `BAD_REQUEST` | 缺 ID、非法字段、错误类型或不支持的版本 | 修正请求，修改内容时使用新 request_id |
| `MESSAGE_NOT_FOUND` | 无记录或指定目标是其他设备 | 停止申请该留言，不自动换下一条，不泄露其他设备专属留言 |
| `MESSAGE_EXPIRED` | 到期或已覆盖 | 停止申请该留言，不自动换下一条 |
| `MESSAGE_PERMISSION_REVOKED` | 好友关系或原关系代次失效，或目标设备已解绑导致留言失效 | 停止申请该留言，不绕过权限 |
| `MESSAGE_BUSY` | 同账号同留言已有有效资格或传输 | 不影响已有授权；停止自动申请，等待用户再次明确收听 |
| `AUDIO_UNAVAILABLE` | 文件不可提供 | 本次未签发地址，不按成功处理 |
| `RATE_LIMITED` | 部署限流 | 本次未创建资格；按返回的建议等待时间退避，不自动播放 |
| `INTERNAL` | 已确认本次签发未提交 | 本次未签发地址，可反馈收听申请失败，不自动换下一条 |
| `SERVICE_UNAVAILABLE` | 暂不能受理或读取，确认本次签发未提交 | 当前收听交互内可有限重试，使用新请求编号，不自动下载或播放 |
| `COMMIT_UNCERTAIN` | 无法确认签发事务结果 | 可能已签发，不能认定未处理；再次申请按当前占用检查，不恢复原回执 |

除 `COMMIT_UNCERTAIN` 这种提交结果尚不确定的情况外，错误不会产生本次下载授权或首次已听标记，也不会撤销此前已有的已听状态。按 code 判断结果，不解析中文 message；MQTT 断开或仅收到 PUBACK 都不能证明业务成功或失败。收听申请不使用 REQUEST_CONFLICT、REQUEST_IN_PROGRESS，也不保存可恢复的历史请求结果。

#### 4.2.4 未收到结果与重试

收听申请不恢复原结果；包括 MQTT 传输层重投在内，服务端每次都按当前留言权限、保留期和下载占用处理。复用 request_id 也不保证返回原地址。

| 情况 | 设备处理 |
| --- | --- |
| 连接正常但没有结果，或返回 COMMIT_UNCERTAIN、SERVICE_UNAVAILABLE | 仅在当前用户收听交互内有限等待、重试，每次尝试使用新 request_id；忽略旧尝试的迟到响应。等待时间和次数需联调确定，不无限重试 |
| 再次申请时已有有效资格或传输 | 返回 MESSAGE_BUSY，不取回原 token，也不延长原资格；停止自动申请，等待用户再次明确收听 |
| 占用结束或释放后再次申请 | 重新签发地址及本次下载有效期，不改变首次已听时间和留言到期时间 |
| 已取得地址但下载失败 | 不重试旧 token；仅用户明确再次收听时重新申请，不自动续传或重播 |
| MQTT 断线、重连 | 先重新订阅，不自动补发旧操作；服务端仅补发本设备尚未提醒的有效未听留言，已提醒过的不重发 |

设备只需保留本次交互的 message_id 和当前尝试编号，不需本地收件箱；上下文丢失不能按昵称猜 ID。若服务端已签发但设备没收到回执，该留言也已标记已听，不会在重连后再次提醒。网络重投或重复申请可能在占用释放后签发新地址，因此设备必须忽略迟到、重复结果，不能因此自动再次下载或播放。

申请地址成功无需播报；确定失败可反馈用户，不播报程序错误或鉴权细节。日志不记录 token。

### 4.3 多设备与重听

1. 首次签发地址后，仅本条 `message_id` 标记已听，停止新提醒和上线补发，不发送状态同步或撤销旧提醒。
2. 原目标设备仍可凭旧提醒重听；不能用同账号其他设备申请。同账号 A、B 各收到一条留言时，A 收听不影响 B 的留言。
3. 同一条留言同时仅一份有效下载资格或一条传输。占用中返回 `MESSAGE_BUSY`；其他留言不受影响，不建立设备级全局忙闲锁。
4. 未使用资格过期、GET 完成、断开或超时释放；实际扬声器播放不在服务端互斥范围。
5. 请求重复到达不恢复原资格，按当前占用处理；释放后可签发新地址。用户明确重新收听使用新 request_id，旧凭据已使用或过期不复活；重听不延长留言保留期。
6. 已到期、覆盖、关系失效或设备换主仍按原权限拒绝；“允许旧提醒重听”不绕过这些限制。

每账号默认保留最多 50 条有效留言；新成功投递覆盖保存最早一条。未听从保存起 30 天，首次签发地址后从该时刻保留 7 天；重听不续期。配置变化不重算旧记录，到期以实际响应为准。

同账号不同设备各有独立的留言 ID、已听状态、期限和下载占用；每条目标记录在账号容量中各计一条。

## 5. 音频 HTTP 公共要求

- **地址与凭据**：原样使用本次授权的 URL；token 只放 `Authorization` 请求头，不放 URL 或日志，不跨设备、用途复用。MAC 请求头不能代替凭据。不自动跟随重定向。
- **文件传输**：使用 `application/octet-stream` 原始文件字节，不使用 multipart、Base64、JSON 包装或压缩编码；服务端不改变文件格式。
- **版本**：按授权绑定的业务版本处理；音频请求不额外传 version 字段、版本请求头或查询参数。
- **异常处理**：不支持断点续传、Range、预取、自动重传或自动重播。结果不确定时保留关联标识，不直接判定发送失败。

HTTP 的请求头 `X-Request-ID` 为可选 string，使用 1～80 个 ASCII 字母、数字、`.`、`-`、`_`；省略由服务端生成。它仅关联一次 HTTP 尝试，不作单次凭据去重键，也不代替 batch_id 或 message_id。服务端 JSON 响应中 request_id 和响应头 X-Request-ID 一致。

**先判断响应是什么**

| 操作与结果 | 响应体 | 设备处理 |
| --- | --- | --- |
| PUT 成功，HTTP 200 | application/json | 按 6.2 节检查 code、批次和逐目标结果，不能将“文件发完”当成发送成功 |
| GET 成功，HTTP 200 | application/octet-stream | 核对实际字节数、Content-Length 和授权中的 size_bytes 一致 |
| 应用返回错误 | application/json | 读取 code、error 和可选 data，按对应错误表处理 |
| 断网、代理错误或正文中断 | 可能没有统一 JSON | 不尝试从残缺文件尾部解析错误，不直接认定操作已失败 |

PUT 的所有应用响应，以及 GET 在音频响应开始前的应用错误，使用以下 JSON 字段；各值由服务端返回：

| 字段 | 类型 | 返回条件 | 来源 | 含义与使用方式 |
| --- | --- | --- | --- | --- |
| `version` | string | 必返 | 留言业务服务 | 返回音频授权绑定的业务版本，当前为 `"1.0.0"`；成功与错误均包含，未识别授权的错误也使用该格式 |
| `request_id` | string | 必返 | 留言业务服务 | 回显设备端 HTTP 跟踪编号，省略时自行生成；与 X-Request-ID 响应头一致 |
| `code` | string | 必返 | 留言业务服务 | 生成稳定业务码，成功为 OK；结合本接口 data 判断 |
| `message` | string | 必返 | 留言业务服务 | 生成完整中文反馈，不解析文字判断状态 |
| `data` | object 或 null | 必返 | 留言业务服务 | 组装上传结果或有权读取的错误上下文，具体字段见 6.2、6.3 节 |
| `error` | object 或 null | 必返 | 留言业务服务 | 成功为 null；错误时仅包含补充数据 details，按对应接口错误码表处理 |
| `error.details` | object | error 非 null 时必返 | 留言业务服务 | 返回补充信息，无内容为 `{}`，见下表；不回显 token |

### 5.1 错误补充字段

下列字段仅在识别到有权访问的上下文时返回，不要求每个错误携带全部字段。

| 字段 | 位置 | 类型 | 返回条件 | 来源 | 含义与使用方式 |
| --- | --- | --- | --- | --- | --- |
| `max_bytes` | error.details | integer | FILE_TOO_LARGE 且识别合法批次时必返 | 留言业务服务 | 返回本批次允许的最大总字节数，不是单包上限 |
| `received_bytes` | error.details | integer | 可选 | 留言业务服务 | 统计已读取累计量，读取正文前拒绝可为 0；不是完整文件最终大小 |
| `upload_token_state` | error.details | string | 识别上传授权后可返回 | 留言业务服务 | 返回 unused、consumed、revoked、expired，不表示有重传许可 |
| `message_id` | error.details | string | 有权识别收听或下载对象时可返回 | 留言业务服务 | 返回相关留言 ID，不自动换另一条 |
| `retry_after_seconds` | error.details | integer | 限流时可返回 | 留言业务服务 | 计算建议等待秒数；HTTP 返回时同时给 Retry-After，MQTT 不带 HTTP 头 |

HTTP 错误响应带 `Content-Type: application/json`、`Cache-Control: no-store` 和 `X-Request-ID`；MQTT 使用同名业务字段，但没有 HTTP 响应头。

## 6. PUT 上传音频

### 6.1 请求

#### 6.1.1 上传前准备

准备完整音频文件，并取得本次 batch_id 和 upload 授权。下表是调用前需要具备的信息，不是 PUT JSON 请求体；均由留言业务服务签发，经设备后台服务转交，设备端不自行生成或改写。

| 参数 | 类型 | 是否必须具备 | 来源 | 含义与使用方式 |
| --- | --- | --- | --- | --- |
| `batch_id` | string | 是 | 留言业务服务 | 生成本次发送编号，关联最终结果，不因一次 HTTP 尝试更换；已包含于上传 URL |
| `upload.url` | string | 是 | 留言业务服务 | 生成本次完整上传 URL，直接使用，不自行拼路径 |
| `upload.method` | string | 是 | 留言业务服务 | 指定固定方法 PUT，不能换为 POST |
| `upload.token` | string | 是 | 留言业务服务 | 签发本次单次凭据，用于 Authorization，不是 URL 参数 |
| `upload.expires_at` | string | 是 | 留言业务服务 | 计算最晚开始上传的 RFC 3339 时刻，按该服务时钟判断 |
| `upload.valid_for_seconds` | integer | 是 | 留言业务服务 | 返回签发时的开始窗口，默认 180 秒，不从设备收到参数时重新计时 |
| `upload.processing_timeout_seconds` | integer | 是 | 留言业务服务 | 返回受理后的总处理时限，默认 60 秒，与开始窗口独立 |
| `upload.max_bytes` | integer | 是 | 留言业务服务 | 返回整份文件上限，默认 2,097,152 字节，等于上限允许 |
| `upload.max_recording_seconds` | integer | 是 | 留言业务服务 | 返回设备录音上限，当前 30 秒，由设备端控制 |
| `upload.content_type` | string | 是 | 留言业务服务 | 指定 application/octet-stream，对应 PUT 的 Content-Type |

路径示例为 `/v1/audio/uploads/{batch_id}`，实际使用本次 upload.url。

#### 6.1.2 发送 HTTP 请求

把文件的原始字节直接放进请求体，不能把上述 upload 对象作为 JSON 发给上传地址：

```http
PUT /v1/audio/uploads/batch_001 HTTP/1.1
Authorization: Bearer <upload_token>
X-Device-MAC: 02:00:00:00:00:01
X-Request-ID: upload-001
Content-Type: application/octet-stream
Content-Length: 96000

<96000 bytes of the original file>
```

| 参数 | 位置 | 类型 | 必填 | 来源 | 含义与填写方式 |
| --- | --- | --- | --- | --- | --- |
| `batch_id` | 路径，已包含于 upload.url | string | 是 | 留言业务服务 | 取本次授权绑定的发送编号，不另传 JSON，不替换 URL 内的值 |
| `Authorization` | 请求头 | string | 是 | 留言业务服务 | 取本次 upload.token，填 `Bearer <upload.token>`，不可自行生成或使用其他接口凭据 |
| `X-Device-MAC` | 请求头 | string | 是 | 设备端 | 从本机资料取得实际发送设备的规范化 MAC，必须与凭据绑定一致；不独立认证硬件 |
| `X-Request-ID` | 请求头 | string | 否 | 设备端 | 自行生成 HTTP 跟踪编号，省略则由留言业务服务生成；不赋予重复上传能力 |
| `Content-Type` | 请求头 | string | 是 | 留言业务服务 | 取 upload.content_type，固定 application/octet-stream，不使用 multipart 或 audio/ogg |
| `Content-Length` | 请求头 | 十进制整数文本 | 是 | 设备端 | 自行或通过 SDK 计算录完后文件的精确字节数，必须为正整数；HTTP/1.1 不接受 chunked 替代 |
| `Content-Encoding` | 请求头 | string | 否 | 设备端 | 按约定省略或填 identity，不接受 gzip 等压缩编码 |
| 完整文件 | 原始请求体 | binary | 是 | 设备端 | 录制并准备完整文件，最大值取 upload.max_bytes；直接发送文件字节，不加 JSON、Base64 或服务端封装 |

#### 6.1.3 两个时限如何计算

| 时限 | 从何时开始 | 设备需要注意 |
| --- | --- | --- |
| 开始使用窗口，默认 180 秒 | 服务端签发授权 | 不是设备收到授权时开始；须在 expires_at 前让合法 PUT 被服务端受理 |
| 总处理时限，默认 60 秒 | 合法 PUT 被服务端受理 | 包含接收、保存、权限复核和业务提交，不按每次发送数据刷新 |

例如 10:00:00 签发，expires_at 为 10:03:00；10:02:50 合法受理上传，则总处理截止为 10:03:50，不会在 10:03:00 截断。上述默认值均以本次授权实际返回为准。

设备先录完不超过 30 秒并准备完整文件，再 PUT 一次；服务端同时检查声明和实际接收字节数。超过开始窗口仍未受理，或受理后超过处理时限仍未提交，批次终结为 failed。第二条连接不能替换、续传或复用原上传。

错误处理见 6.4 节。超限请求可能提前断开，设备不一定能读到完整 JSON。

### 6.2 最终成功

HTTP 200，JSON：

```json
{
  "version": "1.0.0",
  "request_id": "upload-001",
  "code": "OK",
  "message": "留言已发送至1个目标，另有1个目标未能发送。",
  "data": {
    "batch_id": "batch_001",
    "state": "sent",
    "size_bytes": 96000,
    "completed_at": "2026-11-29T10:00:37+08:00",
    "results": [
      {
        "account_id": "account-b",
        "receiver_mac": "02:00:00:00:00:02",
        "status": "sent",
        "code": "OK",
        "message": "留言已发送。"
      },
      {
        "account_id": "account-c",
        "receiver_mac": "05:00:00:00:00:02",
        "status": "failed",
        "code": "PEER_REMOVED",
        "message": "你已不在对方的好友列表中。"
      }
    ]
  },
  "error": null
}
```

state=sent 表示至少一个目标发送成功，可能部分失败。设备检查 results，并按完整 message 自行提示，同批次只提示一次；不需要上报“提示完成”，也没有发送结果 MQTT。

JSON 外层字段见第 5 节，成功 `data`：

| 字段 | 类型 | 返回条件 | 来源 | 含义与使用方式 |
| --- | --- | --- | --- | --- |
| `batch_id` | string | 必返 | 留言业务服务 | 返回本次发送编号，用于关联，不是留言 ID |
| `state` | string | 必返 | 留言业务服务 | 返回最终批次状态，成功响应固定 sent，不意味着所有目标都成功 |
| `size_bytes` | integer | 必返 | 留言业务服务 | 统计成功保存的完整文件总字节数，应与上传文件长度一致 |
| `completed_at` | string | 必返 | 留言业务服务 | 记录终态提交时间，不是设备播放完成时间 |
| `results` | array<object> | 必返 | 留言业务服务 | 组装本次申请去重后的全部目标结果，包括失败项；同账号不同指定设备分别一项 |
| `results[].account_id` | string | 每项必返 | 留言业务服务 | 从本次申请取得此项接收方账号，按 ID 对应结果，不从中文取身份 |
| `results[].receiver_mac` | string | 每项必返 | 留言业务服务 | 目标设备的规范 MAC；与 account_id 一起匹配目标 |
| `results[].status` | string | 每项必返 | 留言业务服务 | 判定最终结果为 sent 或 failed，不应剩余 pending 项 |
| `results[].code` | string | 每项必返 | 留言业务服务 | 生成结果码，sent 为 OK；failed 原因见下列逐目标表 |
| `results[].message` | string | 每项必返 | 留言业务服务 | 生成本目标完整中文结果，不作状态判断条件 |

| 逐目标失败 code | 含义与处理 |
| --- | --- |
| `SELF` | 目标是自己所属账号，不投递给自己 |
| `NOT_FRIENDS` | 无自己可见关系或目标不存在，不泄露账号是否存在 |
| `PEER_REMOVED` | 对方已移除自己，不再允许联系 |
| `RELATION_CHANGED` | 原关系版本变化，删后重加不能恢复本次旧批次权限 |
| `TARGET_DEVICE_CHANGED` | 申请后目标设备解绑，本目标失效，不转投其他设备 |

上述失败项不撤销其他目标已提交的成功结果；最终全部无有效目标则按 6.4 节 `NO_VALID_TARGETS` 返回整批失败，不返回本节成功响应。

收到完整 JSON、HTTP 200、`code=OK`、`data.state=sent` 且 `data.batch_id` 与本次上传一致，才按发送成功处理；仍需检查逐目标结果。文件发完不代表发送成功，响应丢失不能判定失败。接收方可能先收到通知，发送设备再收到 HTTP 最终响应。

### 6.3 错误响应与超限示例

错误使用第 5 节的 JSON 外层结构。以下 data 字段按可确定、有权读取的上下文返回，不能假定每次错误都有完整批次结果：

| data 字段 | 类型 | 返回条件 | 来源 | 含义与使用方式 |
| --- | --- | --- | --- | --- |
| `batch_id` | string | 已识别且有权读取批次时可返回 | 留言业务服务 | 返回本次发送编号，不是新批次 |
| `state` | string | 可靠确定时可返回 | 留言业务服务 | 返回 pending、uploading、sent、failed；没有该字段不能推断终态 |
| `failure_code` | string 或 null | 有可靠批次状态时可返回 | 留言业务服务 | 返回整批 failed 的原因，其他状态为 null；本次请求被拒绝不代表整批失败 |
| `results` | array<object> | 已知逐目标结果时可返回 | 留言业务服务 | 返回可靠且有权读取的逐目标结果，字段同 6.2 节，常见于投递时已无有效目标 |

文件大小超限时，例如 HTTP 413：

```json
{
  "version": "1.0.0",
  "request_id": "upload-001",
  "code": "FILE_TOO_LARGE",
  "message": "留言文件过大，发送失败。",
  "data": {
    "batch_id": "batch_001",
    "state": "failed",
    "failure_code": "FILE_TOO_LARGE"
  },
  "error": {
    "details": {
      "max_bytes": 2097152,
      "received_bytes": 0,
      "upload_token_state": "revoked"
    }
  }
}
```

声明大小已超限时，received_bytes 可为 0；传输中超限时为实际已读取字节数。收到本例 `state=failed` 表示本次上传失败、不投递或通知。服务器或网关也可能提前关闭连接；未收到完整响应时按结果不确定处理，不自动重传。

### 6.4 上传错误表

下表说明错误对本次上传的影响及设备处理方式。错误不撤销已经成功的发送结果。

| HTTP | code | 触发条件 | 对本次上传的影响 | 设备处理 |
| --- | --- | --- | --- | --- |
| 400 | `BAD_REQUEST` | 路径、跟踪字段或请求形式错误 | 未识别授权资源时无副作用 | 修正请求，不自动重传文件 |
| 400 | `EMPTY_UPLOAD` | 合法 pending 上传声明零字节 | 批次 failed、凭据作废，无文件投递 | 提示失败，等待用户重新发起 |
| 400 | `UPLOAD_INCOMPLETE` | 已受理后断开或实际长度不符 | 确认未提交时 failed、清理、凭据不可复用；断网时可能无响应 | 收到此码按失败处理；断网无回执时保留标识核实，不重传 |
| 401 | `UNAUTHORIZED` | 缺少或无法识别音频凭据 | 不泄露批次、不改变合法上传 | 停止调用，核对凭据，不盲目重传 |
| 403 | `TOKEN_SCOPE_MISMATCH` | 已识别 token 但设备、用途或路径不匹配 | 不消费、不变更绑定批次 | 核对本次 URL、设备 MAC 和凭据，不混用授权 |
| 403 | `DEVICE_REVOKED` | 发送设备解绑，授权已撤销 | 拒绝旧授权；原未完成批次按撤销流程 failed | 停止使用旧授权 |
| 404 | `BATCH_NOT_FOUND` | 合法调用范围内无该资源 | 不创建批次 | 保留关联标识供排查，不自行新建或重传 |
| 405 | `METHOD_NOT_ALLOWED` | 上传路径使用非 PUT 方法 | 不消费凭据，不终结批次；响应含 Allow: PUT | 修正 SDK 方法配置，不自动重传文件 |
| 408 | `UPLOAD_TIMEOUT` | 合法上传超过本次 processing_timeout_seconds 且未提交 | failed、清理、凭据作废 | 收到此码按失败处理，不重传 |
| 409 | `UPLOAD_IN_PROGRESS` | 已有合法上传在进行 | 不干扰原上传，不延长截止时间 | 不再发 PUT；以原上传最终响应为准 |
| 409 | `BATCH_FINALIZED` | 批次已 sent/failed | 返回有权获取的现有终态，不再上传、不回滚 | 按现有结果处理 |
| 409 | `TOKEN_USED` | 凭据已消费，且不适用上述状态提示 | 不复活凭据或重置批次 | 保留关联标识供核实，不重复 PUT |
| 410 | `UPLOAD_EXPIRED` | pending 超过开始使用期限 | 过期批次 failed、凭据作废 | 提示失败，等待用户重新发起 |
| 411 | `CONTENT_LENGTH_REQUIRED` | 合法 pending 请求没有声明长度 | failed、凭据作废 | 修正设备请求，新业务由用户发起 |
| 400 | `INVALID_CONTENT_LENGTH` | 非法、冲突或不支持的传输分帧 | HTTP 层可能直接断开；识别合法 pending 后失败并清理 | 修正 SDK，不重放音频 |
| 413 | `FILE_TOO_LARGE` | 声明或实际累计量超过 max_bytes | failed、凭据作废、清理；返回 max_bytes | 提示失败，检查文件上限，等待用户重新发起 |
| 415 | `UNSUPPORTED_CONTENT_TYPE` | 合法 pending 上传类型不符 | failed、凭据作废 | 修正 Content-Type；原批次已失败，不重传 |
| 415 | `UNSUPPORTED_CONTENT_ENCODING` | 合法 pending 上传使用压缩编码 | failed、凭据作废 | 关闭压缩编码；原批次已失败，不重传 |
| 422 | `NO_VALID_TARGETS` | 投递复核时所有原有效目标失去权限 | failed、清理；results 说明各目标原因 | 按逐目标原因提示失败，等待用户重新发起 |
| 429 | `RATE_LIMITED` | 尚未受理时达到部署限流 | 不消费 token，不终结批次，原期限不延长 | 停止自动上传，保留标识，不自动重传 |
| 500 | `STORAGE_FAILED` | 已确认文件存储失败，且业务未提交 | failed、清理、凭据不可复用 | 提示失败，等待用户重新发起 |
| 500 | `COMMIT_FAILED` | 已确认本次发送未提交成功 | 批次 failed，凭据不可复用 | 提示失败，等待用户重新发起 |
| 503 | `COMMIT_UNCERTAIN` | 无法确认本次发送是否成功 | 不能确定最终状态 | 保留关联标识供核实，不宣称成功或失败，不重传 |
| 503 | `SERVICE_UNAVAILABLE` | 受理前无法完成基础校验，确认未提交 | 不消费凭据，原期限不延长 | 停止调用，保留标识，不盲目重传 |

重复 PUT 不是重试方式。未收到完整业务响应，或收到 `COMMIT_UNCERTAIN` 时，保留 batch_id、request_id，不直接提示“未发送”，也不自动重传。

### 6.5 调用示例

以下为 Bash/curl 示例，UPLOAD_URL、UPLOAD_TOKEN、SENDER_MAC 使用本次上传参数，message.bin 是已经准备好的文件。curl 从文件计算 Content-Length；不使用 --retry 或 --location。

```bash
curl --silent --show-error --include \
  --request PUT "${UPLOAD_URL}" \
  --header "Authorization: Bearer ${UPLOAD_TOKEN}" \
  --header "X-Device-MAC: ${SENDER_MAC}" \
  --header "X-Request-ID: upload-001" \
  --header "Content-Type: application/octet-stream" \
  --data-binary @message.bin
```

实际 SDK 的总等待时间应大于 upload.processing_timeout_seconds 并为建连和响应返回预留余量，不能用小于服务端处理时限的客户端超时作为发送失败依据。示例不表示可使用无限客户端等待。

## 7. GET 下载音频

### 7.1 请求

先按 4.2 节取得本次 download 授权，再使用 download.url 发普通 GET，无请求体、无查询参数。不要根据通知自行拼接 URL，也不需要提前 HEAD 探测。

| 参数 | 位置 | 类型 | 必填 | 来源 | 含义与填写方式 |
| --- | --- | --- | --- | --- | --- |
| `message_id` | 路径，已包含于 download.url | string | 是 | 留言业务服务 | 取本次下载授权绑定的 ID，不替换 URL 内的值，不用 event_id 或 batch_id |
| `Authorization` | 请求头 | string | 是 | 留言业务服务 | 取本次 download.token，填 `Bearer <download.token>`，仅本次设备、留言、用途有效 |
| `X-Device-MAC` | 请求头 | string | 是 | 设备端 | 从本机资料取得接收设备的规范化 MAC，须与授权绑定一致 |
| `X-Request-ID` | 请求头 | string | 否 | 设备端 | 自行生成下载跟踪编号，省略则由留言业务服务生成；不用于重放下载 |
| `Accept` | 请求头 | string | 否 | 设备端 | 按约定选择，建议 application/octet-stream；省略也返回原始二进制文件 |
| `Accept-Encoding` | 请求头 | string | 否 | 设备端 | 按约定选择，建议 identity；成功响应不做压缩编码，不启用 SDK 自动变换文件内容 |

请求：

```http
GET /v1/audio/messages/msg_b_001 HTTP/1.1
Authorization: Bearer <download_token>
X-Device-MAC: 02:00:00:00:00:02
X-Request-ID: download-001
Accept: application/octet-stream
Accept-Encoding: identity
```

只支持普通 GET，不发 HEAD、Range 或 If-Range，不重试相同 URL/token；不支持的方法和请求头见 7.3 节错误表。

### 7.2 成功响应与处理

成功 HTTP 200，响应体是文件，不是 JSON：

```http
HTTP/1.1 200 OK
Content-Type: application/octet-stream
Content-Length: 96000
Cache-Control: no-store
X-Request-ID: download-001

<exactly the original 96000 file bytes>
```

| 成功响应项 | 类型 | 返回条件 | 来源 | 含义与使用方式 |
| --- | --- | --- | --- | --- |
| `Content-Type` | 响应头文本 | 必返 | 留言业务服务 | 指定 application/octet-stream，不是 JSON |
| `Content-Length` | 十进制整数文本 | 必返 | 留言业务服务 | 返回原文件精确总字节数，设备端对照实际接收量判断完整性 |
| `Cache-Control` | 响应头文本 | 必返 | 留言业务服务 | 指定 no-store，不经共享缓存保存授权音频 |
| `X-Request-ID` | 响应头文本 | 必返 | 留言业务服务 | 回显设备端下载跟踪编号，省略时自行生成 |
| 响应体 | binary | 必返 | 留言业务服务 | 返回原样保存的发送设备文件字节，不包含业务信封，不追加 JSON，不说明是否播放成功 |

- 服务器不重新分包或按 60 ms 节奏发送，设备按双方约定解析文件和控制播放时钟；文件下载不等于播放成功。
- 合法 GET 开始时消费本次凭据并将资格转为传输占用；传输结束、断开、超时释放。不增加设备“下载完成”或“播放完成”请求。
- 如果音频响应头已经发出，后续故障只能中止连接，不能在音频尾追加 JSON；实际接收量须与 Content-Length、download.size_bytes 一致，否则按下载失败处理。
- 下载失败不撤销已听标记。用户明确再听时重新发 message.play，新 request_id 领取新凭据，从头下载；不自动续传或重播。
- GET 前及传输中检查固定目标 MAC、好友关系和撤销状态；同账号其他设备不能用旧提醒或凭据绕过。权限失效时停止尚未发出的服务端数据。已下载、缓存或播放内容无法撤回。

### 7.3 下载错误

| HTTP | code | 场景 | 处理 |
| --- | --- | --- | --- |
| 400 | `BAD_REQUEST` | 路径、跟踪字段或请求形式错误 | 修正请求；不因此获得重复使用凭据的权限 |
| 401 | `UNAUTHORIZED` | 凭据缺失或无法识别 | 不改变合法授权，停止请求 |
| 403 | `TOKEN_SCOPE_MISMATCH` | MAC、用途或收件记录不匹配 | 不消费、不占用其他设备资格 |
| 403 | `DEVICE_REVOKED` | 目标设备解绑，授权已撤销 | 停止使用旧授权 |
| 403 | `MESSAGE_PERMISSION_REVOKED` | 好友关系、原关系版本或目标留言失效 | 撤销授权、释放其占用，不绕过权限 |
| 404 | `MESSAGE_NOT_FOUND` | 无此记录或无权访问 | 不泄露其他收件箱，不换下一条 |
| 409 | `TOKEN_USED` | 下载 token 已使用 | 不复活；仅用户明确再次收听时，用新 request_id 重新申请地址 |
| 409 | `DOWNLOAD_IN_PROGRESS` | 同一下载凭据已有传输 | 不干扰原传输，不建立第二条连接 |
| 410 | `DOWNLOAD_EXPIRED` | 未使用资格超时 | 释放该资格；仅用户明确再次收听时，用新 request_id 重新申请地址 |
| 410 | `MESSAGE_EXPIRED` | 留言已到期或覆盖 | 作废授权、释放占用，不再申请原留言 |
| 400 | `RANGE_NOT_SUPPORTED` | Range / If-Range | 不消费 token，不释放仍有效资格；修正请求 |
| 405 | `METHOD_NOT_ALLOWED` | HEAD / 非 GET | 不消费 token，不释放仍有效资格；修正请求，响应含 Allow: GET |
| 408 | `DOWNLOAD_TIMEOUT` | 已受理下载超过传输期限且尚可返回 JSON | 释放占用，已消费 token 不恢复；用户明确再次收听才重新申请 |
| 429 | `RATE_LIMITED` | 未受理下载前限流 | 不消费 token、不续期原资格；不自动播放 |
| 500 | `AUDIO_UNAVAILABLE` | 有权记录对应文件缺失或损坏 | 本次授权失效，不将其判断为设备音频格式错误 |
| 503 | `SERVICE_UNAVAILABLE` | 尚未受理前暂不可用 | 不消费 token，原期限继续流逝；不自动重播 |

下载传输期限超时若尚未返回正文可返回 `408 DOWNLOAD_TIMEOUT`；已开始正文则中断，不追加 JSON。已消费 token 不因失败恢复可用，旧已听状态不回退。设备按本表 code 处理，留言已听状态不代表文件已完整下载。

### 7.4 调用示例

以下变量均来自本次 download 授权及本设备资料。示例不自动重试或跳转；HTTP 4xx/5xx 时 curl 返回失败，不把错误 JSON 保存成音频。

```bash
curl --silent --show-error --fail \
  "${DOWNLOAD_URL}" \
  --header "Authorization: Bearer ${DOWNLOAD_TOKEN}" \
  --header "X-Device-MAC: ${RECEIVER_MAC}" \
  --header "X-Request-ID: download-001" \
  --header "Accept: application/octet-stream" \
  --header "Accept-Encoding: identity" \
  --dump-header download.headers \
  --output message.bin
```

只有 curl 成功结束、HTTP 为 200、Content-Type 为 application/octet-stream，且文件大小、响应 Content-Length、download.size_bytes 三者一致，才能将文件视为完整下载。失败时 message.bin 可能是残缺文件，不能直接播放或续传；用户明确再次收听时重新申请地址。SDK 总等待时间应大于本次 transfer_timeout_seconds，并为建连及响应留出余量。

curl 的 --fail 仅用于本示例判断下载失败；实际 SDK 需在收到 HTTP 错误时读取 JSON，按 7.3 节的 code 处理，不能只检查是否生成了文件。
