# 设备后台接口文档

本文定义设备后台服务调用留言业务服务的接口。后台提供每次操作所需的账号、昵称和设备信息；留言业务服务不反查设备后台。本文是待实现的接口契约，不代表运行中的服务已切换。

## 1. 接口目录

| 接口 | 方法与路径 |
| --- | --- |
| [建立好友关系](#31-建立好友关系) | `POST /v1/friendships/add` |
| [删除好友关系](#32-删除好友关系) | `POST /v1/friendships/remove` |
| [查询好友列表](#33-查询好友列表) | `GET /v1/friendships` |
| [申请发送留言](#41-申请发送留言) | `POST /v1/message-batches` |

## 2. 公共请求与响应

### 2.1 公共请求格式

- 所有接口使用 HTTPS，请求头 `Authorization: Bearer <后台凭据>`，凭据由留言业务服务提供，不能转给设备。POST 使用 `Content-Type: application/json`，参数在 UTF-8 JSON 正文；GET 参数在查询串。
- `version` 可省略，默认且当前仅支持字符串 `"1.0.0"`。POST 在正文传，GET 在查询串传。POST 必须由后台生成 `request_id`（1～80 个字母、数字、`.`、`_`、`-`）；GET 可通过 `X-Request-ID` 提供，未提供时由留言业务服务生成。
- 账号 ID 为 1～80 个 UTF-8 字节、不含控制字符，不自动裁剪；MAC 为六组冒号分隔的十六进制字节，去首尾空白并转大写。昵称为 1～24 个 Unicode 码点，不全为空白、不含控制字符。必填参数不得省略或传 `null`；拒绝未知字段、重复 JSON 键和不符类型的值。

### 2.2 公共响应格式

HTTP 状态码和 JSON 正文里的 `code` 是两回事：前者是 HTTP 响应状态（如 `200`、`400`），后者是留言业务服务定义的字符串业务结果码（如 `"OK"`、`"BAD_REQUEST"`）。这四个接口处理成功时统一返回 HTTP `200` 和 `"code": "OK"`。响应字段均由留言业务服务生成。

**成功示例：建立好友，HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "friend-add-a",
  "code": "OK",
  "message": "你已添加小蓝为好友。",
  "data": {"account_id":"account-a","peer_account_id":"account-b","status":"ADDED"}
}
```

**失败示例：建立好友时漏传对方账号，HTTP 400**

本次请求未建立好友关系，没有业务结果，因此 `data` 是 `null`。错误原因看 `code`，`message` 仅供展示。

```json
{
  "version": "1.0.0",
  "request_id": "friend-add-missing-peer",
  "code": "BAD_REQUEST",
  "message": "缺少对方账号。",
  "data": null
}
```

| 字段 | 类型 | 返回条件 | 说明 |
| --- | --- | --- | --- |
| `version` | string | 必返 | 实际处理版本 |
| `request_id` | string | 必返 | 匹配本次请求；正常回显请求编号，GET 未提供时由留言业务服务生成 |
| `code` | string | 必返 | **本次接口调用的业务结果码，不是 HTTP 状态码。** `OK` 表示该接口处理成功；例如查询好友成功，即使列表为空也是 `OK`。申请发送返回 `OK` 仅表示至少一个目标通过检查并取得上传信息，不代表留言已发送。失败码见[通用错误](#23-通用错误)及各接口的错误码表 |
| `message` | string | 必返 | 给人看的提示，部分场景可直接播报；不用于判断结果 |
| `data` | object 或 null | 必返 | 成功时为各接口的结果对象；失败时没有业务数据则为 `null`。例如 `NO_VALID_TARGETS` 仍返回 `data.results` |

申请发送留言时，**部分目标通过**返回 `200 / OK`；**全部目标未通过**返回 `422 / NO_VALID_TARGETS`。两种情况都用 `data.results` 查看每个目标的结果。见[申请发送留言](#41-申请发送留言)的两个响应示例。

设备后台根据接口、`code` 和 `data` 决定是否播报，不解析 `message` 做业务判断，也不把每条响应都读出来。查询成功、重复回执和鉴权、参数、去重等对接错误默认不播报。若用户正在等结果且结果暂时无法确认，可提示「现在还确认不了结果。」不要提示操作已经失败。

### 2.3 通用错误

| HTTP | `code` | 含义 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | 参数或版本不合法；修正请求 |
| 401 | `UNAUTHORIZED` | 后台凭据缺失或无效 |
| 409 | `REQUEST_CONFLICT` | 好友变更同一 `request_id` 用了不同接口或参数 |
| 409 | `REQUEST_IN_PROGRESS` | 原好友变更仍在处理 |
| 413 | `REQUEST_TOO_LARGE` | JSON 正文超限，不是音频超限 |
| 415 | `UNSUPPORTED_CONTENT_TYPE` | POST 未使用 JSON |
| 429 | `RATE_LIMITED` | 按响应头 `Retry-After` 指定的秒数等待后，再决定是否重试 |
| 500 | `INTERNAL` | 已确认未提交的服务端错误 |
| 503 | `SERVICE_UNAVAILABLE` | 暂不可受理，写操作确认未提交 |
| 503 | `COMMIT_UNCERTAIN` | 无法确认提交结果；未收到响应时也不能认定未执行 |

### 2.4 请求超时后如何重试

超时、断网或代理未返回本服务的 JSON 时，不能据此认定本服务没有执行。后台仅对这类通信问题，或明确可稍后再试的 `RATE_LIMITED`、`SERVICE_UNAVAILABLE`、`REQUEST_IN_PROGRESS` 和 `COMMIT_UNCERTAIN`，按下表决定是否自动重试。参数、鉴权、请求编号冲突等确定错误不自动重试。

建议每次业务操作首次调用后**最多自动重试 2 次**，分别等待 1 秒和 2 秒；如果有 `Retry-After`，至少等待该头指定的秒数。拿到明确结果、达到重试上限，或本次业务的总等待时间已用完，就停止自动重试；等待加下一次请求会超出总时限时，不发起下一次请求。解绑沿用本节及 [3.2 节](#32-删除好友关系)的处理约定。

| 接口 | 处理方式 |
| --- | --- |
| 建立、删除好友 | 需要核实时，沿用原接口、`request_id`、版本和完整正文，不换编号重做 |
| 查询好友列表 | 可重新查询，返回当前结果 |
| 申请发送留言 | 可重新申请，每次申请独立处理，不恢复旧批次或旧上传地址 |

好友建立和删除按稳定调用方身份及 `request_id` 去重。默认保留 30 天，这是**服务端去重期限**，不是后台重试时长；重试不延长期限，超过期限不得重放旧请求。

| 响应头 | 何时返回 | 如何使用 |
| --- | --- | --- |
| `Retry-After` | 本服务返回 `429 / RATE_LIMITED` 时 | 十进制整数，单位为秒。例如 `2` 表示至少等 2 秒 |
| `Idempotent-Replayed` | 好友建立或删除命中去重记录、返回原结果时 | 值为 `true`；未重放时不返回这个头 |
| `Idempotency-Expires-At` | 好友建立或删除已经保存去重结果，或重放已有结果时 | 原记录去重截止时间，RFC 3339 格式；没有去重记录时不返回这个头 |

## 3. 好友接口

### 3.1 建立好友关系

`POST /v1/friendships/add`。下表为除公共字段外的请求参数，均由设备后台服务提供。

| 字段 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` | string | 是 | 设备后台服务 | 本方向的账号 |
| `peer_account_id` | string | 是 | 设备后台服务 | 已确认的对方账号 |
| `peer_nickname_at_friendship_creation` | string | 是 | 设备后台服务 | 建立好友时看到的对方昵称，不用于身份或权限判断 |

近场两边分别调用一次。第一侧建立双向关系，并保存自己看到的对方昵称；第二侧即使已经是好友，仍补齐本方向尚未保存的昵称。已有快照不覆盖，补齐不更新时间或关系代次；后续改名不自动同步。解除后重新建立，才保存新一轮快照。

接口结果仅通过本次 HTTPS 响应返回设备后台服务。

**请求示例**

```json
{"request_id":"friend-add-a","account_id":"account-a","peer_account_id":"account-b","peer_nickname_at_friendship_creation":"小蓝"}
```

**响应字段**

以下字段位于成功响应的 `data` 中。外层字段见[公共响应格式](#22-公共响应格式)。

| `data` 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` | string | 必返 | 留言业务服务 | 回显本次提交的发起方账号 |
| `peer_account_id` | string | 必返 | 留言业务服务 | 回显本次提交的对方账号 |
| `status` | string | 必返 | 留言业务服务 | `ADDED` 表示建立关系；`ALREADY_FRIENDS` 表示关系已建立，仍可能补齐本方向昵称 |

**错误与异常**

| HTTP | `code` | 含义与处理 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | 账号、昵称缺失或格式不合法，不建立关系；修正请求 |
| 400 | `SELF` | 两个账号相同，不建立关系；核对账号 |

双方已是好友不是错误：返回 `200 / OK`，`status=ALREADY_FRIENDS`，仍可补齐本方向缺失的昵称。超时及重复请求见[公共重试规则](#24-请求超时后如何重试)。

| 场景 | 建议 `message` |
| --- | --- |
| `ADDED` | 你已添加{对方昵称}为好友。 |
| `ALREADY_FRIENDS` | {对方昵称}已经是你的好友了。 |
| `SELF` | 不能加自己为好友。 |

对方昵称取自本次请求的 `peer_nickname_at_friendship_creation`。每次接口只添加一个好友；后台需要合并播报多个结果时，可以说「你已添加小蓝、土豆为好友。」同名时可说「你已添加两位昵称为小蓝的好友。」近场双方请求是同一次交互，后台在同一台设备上只播报一次，不因补齐昵称或重试回执重复播报。

**成功响应：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "friend-add-a",
  "code": "OK",
  "message": "你已添加小蓝为好友。",
  "data": {
    "account_id": "account-a",
    "peer_account_id": "account-b",
    "status": "ADDED"
  }
}
```

### 3.2 删除好友关系

`POST /v1/friendships/remove`。下表为除公共字段外的请求参数，均由设备后台服务提供。

| 字段 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` | string | 是 | 设备后台服务 | 发起删除的账号；有解绑时也是设备解绑前的所属账号 |
| `peer_account_id` | string | 条件必填 | 设备后台服务 | 需要删除的对方账号；不传 `unbind_mac` 时必填 |
| `unbind_mac` | string | 条件必填 | 设备后台服务 | 要清理旧会话、音频授权和旧留言的设备；不传 `peer_account_id` 时必填 |

- 只传 `peer_account_id`：单向从本账号列表删除对方好友，不断开设备；关系不存在返回 `409 / NOT_FRIENDS`。
- 只传 `unbind_mac`：不改好友关系，只清理该设备的旧会话、音频授权和旧留言。
- 两个都传：执行指定好友删除和设备清理。好友已不存在也继续清理；没有旧会话或旧授权是正常情况，处理完成返回 `200 / OK`。
- 两个都不传返回 `400 / BAD_REQUEST`；不得把本账号作为对方账号（`400 / SELF`）。

**请求示例：只清理解绑设备**

```json
{"request_id":"unbind-001","account_id":"account-a","unbind_mac":"02:00:00:00:00:01"}
```

**请求示例：只删除好友**

设备后台完成语音确认后，使用选中的好友账号发起请求。内部候选查询和确认流程见 [语音删除好友](./voice-msg-manager-device.md#57-语音删除好友)。

```json
{"version":"1.0.0","request_id":"friend-remove-001","account_id":"account-a","peer_account_id":"account-b"}
```

**响应字段**

以下字段位于成功响应的 `data` 中。未申请的操作，其对应字段不返回。

| `data` 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` | string | 必返 | 留言业务服务 | 回显账号 |
| `peer_account_id` | string | 请求包含时 | 留言业务服务 | 回显被移除的对方账号 |
| `removed` | boolean | 请求包含 `peer_account_id` 时 | 留言业务服务 | 成功时固定为 `true`，表示对方已不在发起方好友列表；不表示本次一定删除了原有关系 |
| `unbind_mac` | string | 请求包含时 | 留言业务服务 | 回显规范化后的 MAC |
| `unbound` | boolean | 请求包含 `unbind_mac` 时 | 留言业务服务 | `true` 表示旧会话、授权及留言已完成服务端清理，不表示设备后台已完成解绑 |

设备清理按解绑前的 `account_id` 和 `unbind_mac` 执行，不影响同账号的其他设备。发给该设备且尚未过期的旧留言在服务端失效，即使还没听、已经收到提醒或设备重新绑回原账号，也不补发、不转投、不恢复收听。使用同一 `request_id` 重放不得再次清理。若后台未收到响应而回滚自身的设备绑定，本服务不恢复已删除的好友、已撤销的授权或已失效的留言；下一次独立解绑使用新的 `request_id`。

**成功响应：HTTP 200（只清理解绑设备）**

```json
{
  "version": "1.0.0",
  "request_id": "unbind-001",
  "code": "OK",
  "message": "已清理这台设备的旧连接和授权。",
  "data": {
    "account_id": "account-a",
    "unbind_mac": "02:00:00:00:00:01",
    "unbound": true
  }
}
```

**成功响应：HTTP 200（只删好友）**

```json
{
  "version": "1.0.0",
  "request_id": "friend-remove-001",
  "code": "OK",
  "message": "你已将小蓝从好友列表中移除。",
  "data": {
    "account_id": "account-a",
    "peer_account_id": "account-b",
    "removed": true
  }
}
```

同时删除好友和清理设备成功时，`data` 同时返回两组字段，`removed` 和 `unbound` 均为 `true`。即使请求前对方已不在好友列表，`removed` 也为 `true`。

**错误与异常**

| HTTP | `code` | 含义与处理 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | 账号或 MAC 不合法，或 `peer_account_id`、`unbind_mac` 都没传；不执行操作 |
| 400 | `SELF` | `peer_account_id` 等于 `account_id`；不删好友，也不清理设备 |
| 409 | `NOT_FRIENDS` | 仅普通删好友：发起方列表中已无对方；不改动其他关系 |
| 503 | `COMMIT_UNCERTAIN` | 无法确认本次删除及清理结果；不能据此认为本服务未执行。需要核实时沿用原 `request_id` |

带 `unbind_mac` 时，没有对应好友关系、旧会话或旧授权不是错误；仍处理剩余操作，完成后返回 `200 / OK`。后台超时并回滚自身绑定时，本服务不会回滚已完成的删除或清理。

| 场景 | 建议 `message` |
| --- | --- |
| 只删好友成功 | 你已将{对方昵称}从好友列表中移除。 |
| `NOT_FRIENDS` | {对方昵称}已经不在你的好友列表里了。 |
| 只清理设备成功 | 已清理这台设备的旧连接和授权。 |
| 同时删好友并清理设备成功 | 已移除{对方昵称}，并清理这台设备的旧连接和授权。 |

删好友成功时如有原昵称快照，可用该昵称；没有快照时用「对方」，不读账号 ID。后台也可使用本次交互中已确认的昵称组织播报，例如「小蓝已经不在你的好友列表里了。」

带 `unbind_mac` 的成功提示供后台使用，不直接播报成「设备解绑成功」；最终解绑提示由设备后台根据自身结果决定。

### 3.3 查询好友列表

`GET /v1/friendships`。按 `account_id` 一次返回完整好友列表，不分页。查询参数由设备后台服务提供。

| 字段 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` | string | 是 | 设备后台服务 | 要查询的账号 |

**请求示例**

```http
GET /v1/friendships?account_id=account-a&version=1.0.0
Authorization: Bearer <后台凭据>
X-Request-ID: friend-list-001
```

`X-Request-ID` 为可选请求头，`version` 为可选查询参数；GET 不发送 JSON 正文。

**响应字段**

以下字段位于成功响应的 `data` 中。

| `data` 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` | string | 必返 | 留言业务服务 | 回显被查询的账号 |
| `friends` | array<object> | 必返 | 留言业务服务 | 完整好友列表，无好友时为 `[]` |
| `friends[].account_id` | string | 每项必返 | 留言业务服务 | 对方账号 |
| `friends[].nickname_at_friendship_creation` | string 或 null | 每项必返 | 留言业务服务 | 本方向建立好友时的对方昵称，尚无快照时为 `null` |

好友项不返回设备 MAC。

**成功响应：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "friend-list-001",
  "code": "OK",
  "message": "已查到好友列表。",
  "data": {
    "account_id": "account-a",
    "friends": [
      {"account_id": "account-b", "nickname_at_friendship_creation": "小蓝"},
      {"account_id": "account-c", "nickname_at_friendship_creation": null}
    ]
  }
}
```

**错误与异常**

| HTTP | `code` | 含义与处理 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | `account_id` 缺失或非法、版本不支持，或带了不支持的查询参数；修正后重查 |
| 503 | `SERVICE_UNAVAILABLE` | 暂时无法读取；稍后重新查询 |

无好友返回 `200 / OK`，`friends` 为 `[]`；某个好友缺昵称快照时，该项仍返回，昵称为 `null`。不使用游标相关错误码。

查询成功的 `message` 不直接播报。用户主动问好友列表时，由设备后台按 `friends` 组织播报，例如「你的好友有小蓝、土豆。」为空时可说「你还没有添加好友。」昵称缺失时不朗读账号 ID。

## 4. 留言接口

### 4.1 申请发送留言

`POST /v1/message-batches`。下表为除公共字段外的请求参数，均由设备后台服务提供。

| 字段 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `sender_account_id` | string | 是 | 设备后台服务 | 实际录音设备所属账号，由后台确认 |
| `sender_mac` | string | 是 | 设备后台服务 | 实际录音设备 MAC |
| `sender_nickname` | string | 是 | 设备后台服务 | 本次留言的发送方昵称快照，与好友昵称快照无关 |
| `targets` | array | 是 | 设备后台服务 | 1～50 个指定设备目标，按去重前数量检查 |
| `targets[].account_id` | string | 是 | 设备后台服务 | 接收设备所属账号，由后台确认 |
| `targets[].receiver_mac` | string | 是 | 设备后台服务 | 接收设备 MAC；缺失、`null` 或非法值使整个申请返回 `400 / BAD_REQUEST` |

**请求示例**

```json
{
  "request_id": "send-001",
  "sender_account_id": "account-a",
  "sender_mac": "02:00:00:00:00:01",
  "sender_nickname": "小星",
  "targets": [
    {"account_id": "account-b", "receiver_mac": "02:00:00:00:00:02"},
    {"account_id": "account-b", "receiver_mac": "03:00:00:00:00:02"},
    {"account_id": "account-c", "receiver_mac": "05:00:00:00:00:02"}
  ]
}
```

后台确认发送和接收设备归属；本服务使用请求提交的资料，不反查后台、不扩展设备清单。按规范化后的 `(account_id, receiver_mac)` 去重，保留首次出现顺序。好友权限仍按账号检查；同账号的不同目标设备分别投递、独立记录已听状态，共用一份音频。

**响应字段**

`200 / OK` 返回批次信息、逐目标结果和上传信息；`422 / NO_VALID_TARGETS` 的 `data` 只返回 `results`。

| `data` 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `batch_id` | string | 成功必返 | 留言业务服务 | 发送批次编号 |
| `sender_account_id` | string | 成功必返 | 留言业务服务 | 回显发送账号 |
| `sender_mac` | string | 成功必返 | 留言业务服务 | 回显规范化的发送设备 MAC |
| `state` | string | 成功必返 | 留言业务服务 | 固定为 `pending`，表示等待上传，不是发送成功 |
| `created_at` | string | 成功必返 | 留言业务服务 | 批次创建时间，RFC 3339 格式 |
| `results` | array<object> | 成功或全部目标无效时 | 留言业务服务 | 按去重后顺序返回各目标的处理结果 |
| `results[].account_id` | string | 每项必返 | 留言业务服务 | 回显目标账号 |
| `results[].receiver_mac` | string | 每项必返 | 留言业务服务 | 回显规范化的目标设备 MAC，与 `account_id` 一起对应请求目标 |
| `results[].status` | string | 每项必返 | 留言业务服务 | `pending`：本目标通过检查、等待上传；`failed`：本目标未通过、不投递 |
| `results[].code` | string | 每项必返 | 留言业务服务 | 单个目标的业务结果码。`OK` 表示该目标通过检查；如外层 `code` 为 `OK`，某一目标仍可能为 `NOT_FRIENDS`。完整取值见下方逐目标结果表 |
| `results[].message` | string | 每项必返 | 留言业务服务 | 本目标的展示提示，不用于业务判断 |
| `upload` | object | 成功必返 | 留言业务服务 | 本次申请签发的上传信息，见下表 |

`data.upload` 中以下字段均由留言业务服务提供，`upload` 返回时全部必返。

| `upload` 字段 | 类型 | 说明 |
| --- | --- | --- |
| `method` | string | 固定 `PUT` |
| `url` | string | 完整上传地址，原样转交，不自行拼接 |
| `token` | string | 本次上传凭据，原样转交给发起设备，用于上传请求的 `Authorization: Bearer <token>`；不记入日志 |
| `content_type` | string | 固定 `application/octet-stream` |
| `expires_at` | string | 最晚开始上传时间，RFC 3339 |
| `valid_for_seconds` | integer | 从签发起计算的开始窗口，默认 180 秒 |
| `processing_timeout_seconds` | integer | 上传受理后另计的处理时限，默认 60 秒 |
| `max_bytes` | integer | 整个文件的大小上限，默认 2,097,152 字节 |
| `max_recording_seconds` | integer | 录音时长上限 30 秒，由设备控制 |

**错误与逐目标结果**

先判断 HTTP 和外层 `code`，再检查 `data.results`。`200 / OK` 只表示至少有一个目标通过检查，不代表音频已发送。

| 范围 | `code` | 含义与处理 |
| --- | --- | --- |
| HTTP 400 | `BAD_REQUEST` | 发送信息或任一目标参数不合法，例如缺少 `receiver_mac`、MAC 格式错误、目标数超限；整次拒绝，不建批次 |
| HTTP 422 | `NO_VALID_TARGETS` | 全部目标无效；返回 `data.results`，不建批次、不签发上传地址 |
| 逐目标 | `OK` | 本目标通过检查，`status=pending`，等待上传 |
| 逐目标 | `SELF` | 目标是发送方自己的账号，不投递 |
| 逐目标 | `NOT_FRIENDS` | 发起方列表中无该好友，不投递 |
| 逐目标 | `PEER_REMOVED` | 对方已移除发起方，不投递 |

设备存在及归属确认由后台负责，不以查不到本服务内的设备资料作为申请失败条件。申请后好友关系变化、目标设备解绑、上传超时等属于后续处理，设备按[设备端接口文档](device-api.md)处理上传结果，后台不用查询。

| 场景 | 建议 `message` |
| --- | --- |
| 所有目标通过，等待上传 | 你可以发送这条留言了。 |
| 部分目标通过，等待上传 | 可以给{通过的好友昵称}留言。{未通过的好友昵称}这次收不到。 |
| `NO_VALID_TARGETS` | 你的留言暂时发不出去。 |
| 逐目标 `OK` | 可以给对方发留言。 |
| 逐目标 `SELF` | 不能给自己发留言。 |
| 逐目标 `NOT_FRIENDS` | 对方还不是你的好友，不能发留言。 |
| 逐目标 `PEER_REMOVED` | 你现在不能给对方发留言。 |

申请全部通过时通常不必播报。部分通过时，服务可用已保存的好友昵称快照生成提示；昵称缺失时用「有一位」或「有几位接收方」等称呼，不读账号 ID 或 MAC。后台可用本次交互已确认的昵称，结合 `results` 补齐播报，不要求发送接口新增目标昵称。

按 `account_id` 合并结果，同一好友不重复念。一个好友的设备全未通过时，才说不能发给该好友；如果只有部分设备通过，可说「小蓝只有部分设备能接收这条留言。」只有上传最终响应确认投递之后，才能提示「你已给小蓝发送了一条留言。」

**成功响应：HTTP 200（两个设备通过，一个被拒绝）**

```json
{
  "version": "1.0.0",
  "request_id": "send-001",
  "code": "OK",
  "message": "可以给小蓝留言。土豆这次收不到。",
  "data": {
    "batch_id": "batch_0123456789abcdef0123456789abcdef",
    "sender_account_id": "account-a",
    "sender_mac": "02:00:00:00:00:01",
    "state": "pending",
    "created_at": "2026-12-02T10:00:00+08:00",
    "results": [
      {"account_id": "account-b", "receiver_mac": "02:00:00:00:00:02", "status": "pending", "code": "OK", "message": "可以给对方发留言。"},
      {"account_id": "account-b", "receiver_mac": "03:00:00:00:00:02", "status": "pending", "code": "OK", "message": "可以给对方发留言。"},
      {"account_id": "account-c", "receiver_mac": "05:00:00:00:00:02", "status": "failed", "code": "PEER_REMOVED", "message": "你现在不能给对方发留言。"}
    ],
    "upload": {
      "method": "PUT",
      "url": "https://voice.example.com/v1/audio/uploads/batch_0123456789abcdef0123456789abcdef",
      "token": "example-upload-token",
      "content_type": "application/octet-stream",
      "expires_at": "2026-12-02T10:03:00+08:00",
      "valid_for_seconds": 180,
      "processing_timeout_seconds": 60,
      "max_bytes": 2097152,
      "max_recording_seconds": 30
    }
  }
}
```

**失败响应：HTTP 422（全部目标无效）**

```json
{
  "version": "1.0.0",
  "request_id": "send-rejected-001",
  "code": "NO_VALID_TARGETS",
  "message": "你的留言暂时发不出去。",
  "data": {
    "results": [
      {"account_id": "account-c", "receiver_mac": "05:00:00:00:00:02", "status": "failed", "code": "PEER_REMOVED", "message": "你现在不能给对方发留言。"}
    ]
  }
}
```

发送申请不去重。结果不明时可重新申请；即使沿用 `request_id`，也不会恢复旧批次。后台只转交一组上传授权，不查询进度或结果；无人上传的批次会超时，两个批次都上传成功则产生两次留言。此重试规则不适用于设备上传音频。
