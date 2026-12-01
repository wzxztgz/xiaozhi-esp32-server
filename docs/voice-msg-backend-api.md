# 设备后台接口文档

版本：1.0.0 评审稿，更新于 2026-12-01。供设备后台调用本服务，尚未实现、部署或通过真机验证。设备直接调用的接口见[设备端接口文档](device-api.md)。

## 1. 接口目录

点击接口名称查看请求、响应和错误处理。设备与设备后台之间如何交互，不属于本文范围。

| 分类 | 接口 | 方法与路径 |
| --- | --- | --- |
| 设备 | [增加设备](#31-增加设备) | POST `/v1/devices/add` |
| 设备 | [修改设备](#32-修改设备) | POST `/v1/devices/update` |
| 设备 | [删除设备](#33-删除设备) | POST `/v1/devices/delete` |
| 好友 | [建立好友关系](#41-建立好友关系) | POST `/v1/friendships/add` |
| 好友 | [删除好友关系](#42-删除好友关系) | POST `/v1/friendships/remove` |
| 好友 | [查询好友列表](#43-查询好友列表) | GET `/v1/friendships` |
| 留言 | [申请发送留言](#51-申请发送留言) | POST `/v1/message-batches` |

联调前由部署方提供服务地址及后台凭据。设备后台是可信调用方，服务端验证后台凭据，不再检查后台能管理哪些账号、设备或接口；后台内部的用户授权由后台负责。参数、设备归属、好友关系及音频授权仍按各接口规则检查。示例地址、凭据和 ID 均为占位值，不能直接用于生产。

## 2. 公共请求与响应

本节说明所有后台接口共用的请求头、JSON 参数、响应字段和错误处理。各接口的业务参数及完整示例见第 3～5 节。

“来源”统一使用设备后台服务、留言业务服务两个名称，说明字段由哪一方提供。留言业务服务指本文被调用的服务；生成、回显或取自已有资料等具体方式见说明列。

### 2.1 公共请求格式

**服务地址与请求头**

Base URL 由部署方提供，例如 `https://voice.example.com`，此示例不是已部署地址。全部接口使用 HTTPS 并验证证书。

| 请求头 | 必填 | 来源 | 填写方式 |
| --- | --- | --- | --- |
| `Authorization` | 是 | 留言业务服务 | 部署时提供的后台凭据，填 `Bearer <backend_service_token>`；不能使用音频 token |
| `Content-Type` | POST 是 | 设备后台服务 | 固定 `application/json`；GET 无请求体 |
| `Accept` | 否 | 设备后台服务 | 建议 `application/json`，省略仍返回 JSON |
| `X-Request-ID` | 否，GET 使用 | 设备后台服务 | 自行生成查询跟踪编号；省略则由留言业务服务生成，不用于查询去重 |

后台凭据仅用于本文后台接口，不放入 URL、日志或下发给设备，不能用于音频 PUT/GET。

**公共请求参数**

本文统一称“请求参数”，括号标明填写位置：POST 参数放 JSON 正文，GET 参数放 URL 查询串；Authorization 等请求头另列，不放入正文。

POST 使用 JSON 正文，公共字段与各接口的业务字段放在同一层，不另包一层 `data`。以下两项适用于所有 POST；各接口参数表补充具体用途。

| 公共 JSON 参数 | 类型 | 必填 | 来源 | 含义与填写方式 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备后台服务 | 选择业务接口版本，默认 `"1.0.0"`，建议显式传入；不是固件版本 |
| `request_id` | string | 是 | 设备后台服务 | 自行生成，1～80 个 ASCII 字母、数字、`.`、`-`、`_`，建议 UUID；设备及好友变更共用去重编号空间，重试沿用原值；发送申请仅用于匹配响应，每次重新申请使用新编号，不保证去重 |

例如，[增加设备](#31-增加设备)的请求正文为：

```json
{
  "version": "1.0.0",
  "request_id": "device-add-001",
  "mac": "02:00:00:00:00:01",
  "account_id": "account-a"
}
```

其中 `version`、`request_id` 是公共参数；`mac`、`account_id` 是增加设备的业务参数，不是所有接口都要传。

GET 无请求体：`version` 和业务查询参数放查询串；跟踪编号放可选请求头 `X-Request-ID`，格式同上，省略由服务端生成，不用于去重。路径仍为 `/v1`。

**请求约定**

- POST 请求使用 UTF-8 JSON，最大 64 KiB；参数类型须符合定义，必填项不能省略或为 `null`。
- 仅传文档定义的请求字段；未知字段、重复 JSON 键或类型错误返回 HTTP 400、`BAD_REQUEST`。
- `version` 默认 `"1.0.0"`，目前仅支持该版本；不支持的版本返回 HTTP 400、`BAD_REQUEST`。
- 设备及好友变更超时重试使用原 `request_id`、版本和参数；发送申请重试允许创建新批次，见 2.4 节。
- 路径及查询参数须正确 URL 编码。

### 2.2 公共响应格式

本文各接口的响应示例均使用以下外层结构，接口内的“响应字段”解释 `data`。必返表示字段始终存在；可为 `null` 不等于可省略。

成功响应统一使用 HTTP 200、`code=OK`；错误按对应错误码表返回 HTTP 状态和业务码。申请发送成功只表示取得上传授权，不代表音频已发送。

与上面的增加设备请求对应，成功响应为：

```json
{
  "version": "1.0.0",
  "request_id": "device-add-001",
  "code": "OK",
  "message": "设备已增加。",
  "data": {
    "mac": "02:00:00:00:00:01",
    "account_id": "account-a",
    "deleted": false
  },
  "error": null
}
```

| 字段 | 类型 | 返回条件 | 来源 | 含义与用途 |
| --- | --- | --- | --- | --- |
| `version` | string | 必返 | 留言业务服务 | 返回实际处理的业务接口版本，当前为 `"1.0.0"`；不支持版本的错误也按该格式返回 |
| `request_id` | string | 必返 | 留言业务服务 | POST 回显设备后台服务编号；GET 回显跟踪编号，省略或无法解析时自行生成 |
| `code` | string | 必返 | 留言业务服务 | 生成业务码，成功为 `OK`；结合接口结果判断 |
| `message` | string | 必返 | 留言业务服务 | 生成完整中文反馈，仅用于展示，不解析文字判断状态 |
| `data` | object 或 null | 必返 | 留言业务服务 | 组装接口结果；无数据为 null，具体字段见对应接口 |
| `error` | object 或 null | 必返 | 留言业务服务 | 成功为 null；错误时仅包含补充数据 details，业务判断使用 code |
| `error.details` | object | error 非 null 时必返 | 留言业务服务 | 返回有权提供的补充信息，无内容为 `{}`，不含凭据或内部异常 |

服务端 JSON 响应带 `Content-Type: application/json`、`Cache-Control: no-store` 和 `X-Request-ID`，后者与正文编号一致。响应可增加字段，调用方忽略未知响应字段。GET 每次读取当前状态，不因跟踪编号相同返回旧快照。

### 2.3 通用错误

以下错误适用于满足触发条件的接口；各接口另列专有错误。拒绝一次请求不代表其他并发请求或已有业务失败。

| HTTP | code | 含义与处理 |
| --- | --- | --- |
| 400 | `BAD_REQUEST` | 参数、JSON、类型或必填项错误；修正请求，不用原编号提交不同内容 |
| 401 | `UNAUTHORIZED` | 凭据缺失、无效或过期；核对后台凭据，不泄露资源资料 |
| 409 | `REQUEST_CONFLICT` | 仅设备及好友变更：同一去重键内容不同；原结果不变，核对原请求 |
| 409 | `REQUEST_IN_PROGRESS` | 仅设备及好友变更：原请求仍在处理；有界等待后用原路径、原编号、原正文重试 |
| 413 | `REQUEST_TOO_LARGE` | POST JSON 超过上限；不是音频文件超限 |
| 415 | `UNSUPPORTED_CONTENT_TYPE` | POST 不是 application/json；修正请求 |
| 429 | `RATE_LIMITED` | 尚未受理即被限流，无新操作副作用；按 `Retry-After` 秒数退避 |
| 500 | `INTERNAL` | 已确认操作未提交且处理失败；保留原请求供排查，不换编号自动重做 |
| 503 | `SERVICE_UNAVAILABLE` | 暂不可受理或读取，写请求确认未提交；GET 可有界重试，变更按原请求重试，发送申请可重新申请 |
| 503 | `COMMIT_UNCERTAIN` | 写操作是否提交无法确认；不当作确定失败，设备及好友变更按原请求重试，发送申请按 2.4 节重新申请 |

`REQUEST_CONFLICT`、`REQUEST_IN_PROGRESS` 仅用于设备及好友变更，不用于留言发送申请；以上写操作错误均不适用于无副作用的好友列表 GET。

调用方按 `code` 和错误表处理，不解析 `message` 判断结果。

错误示例：

```json
{
  "version": "1.0.0",
  "request_id": "device-add-001",
  "code": "DEVICE_ALREADY_EXISTS",
  "message": "设备已存在，不能重复增加。",
  "data": null,
  "error": {
    "details": {}
  }
}
```

代理错误、断网或超时可能没有本服务 JSON，不能据此认定操作未执行。

### 2.4 请求超时后如何重试

**没收到响应，不代表操作失败。不同接口的重试规则不同：**

| 接口范围 | 重试方式 |
| --- | --- |
| 设备增加、修改、删除；好友建立、删除 | 保留原 request_id、版本和完整正文，取回原处理结果，不重复执行 |
| 申请发送留言 | 可重新申请并使用新 request_id；每次成功申请创建新批次、签发新地址，不恢复旧结果 |
| 查询好友列表 | 可重新查询，返回当前结果 |

**设备及好友变更**

1. 首次请求时，保存接口地址、request_id 和完整 JSON 正文。
2. 请求超时或响应丢失时，用同一调用方身份向原接口重新提交原正文，版本和参数都不改。
3. 在去重期限内，服务端若已处理，返回原处理结果，不重复执行；若尚未处理，则处理这一次请求。重试仍验证后台凭据，使用同一稳定调用方身份。

同一调用方的设备及好友变更不能将同一个 request_id 用于不同接口或不同参数，否则返回 `REQUEST_CONFLICT`。同一编号也不能通过更换 MAC、账号或版本变成新操作。返回原结果不代表资源当前仍处于当时状态。

| 重试响应 code | 怎么处理 |
| --- | --- |
| `OK` | 按原操作成功处理；这是当时的结果，不是资源当前状态 |
| `REQUEST_IN_PROGRESS` | 原请求仍在处理，稍后重试；限制重试次数，不无限循环 |
| `COMMIT_UNCERTAIN` | 暂时无法确认结果，保留原请求，稍后原样重试，不新建操作 |
| `REQUEST_CONFLICT` | 同一编号的内容不一致，核对原正文，不换编号盲目重试 |

其他错误按对应错误表处理。设备或好友关系真正发起新变更时，才使用新的 request_id。

| 响应头 | 来源 | 含义与使用方式 |
| --- | --- | --- |
| `Idempotent-Replayed: true` | 留言业务服务 | 仅设备及好友变更：返回原处理结果，没有重复执行 |
| `Idempotency-Expires-At` | 留言业务服务 | 仅已保存去重结果的设备及好友变更返回：原请求可安全重试的截止时间，RFC 3339 带时区；重试不延长期限 |

去重记录默认保留 30 天，可配置，到期分批清理；期限从原操作完成时计算。超过期限即不保证去重，无论记录是否已被物理清理，后台都不能自动重放旧变更，应先人工核实并协调处理。后台最大重试时间须小于该保留期，不能无限重试；耗尽联调确定的次数后停止自动重试，也不继续提交该资源的后续变更。

**申请发送留言**

未收到响应或返回 COMMIT_UNCERTAIN 时，可以重新申请，不保证恢复原批次；即使复用旧 request_id，服务端也不会按该编号去重。后台只向设备转交选定的一组上传信息，丢弃其他迟到结果。旧批次无人上传则超时失败；两个批次都上传成功会生成两次留言。

**上述规则只适用于申请。设备 PUT 上传音频超时后不能自动重传，也不能因此自动重新申请并重发录音。**

## 3. 设备接口

### 3.1 增加设备

`POST /v1/devices/add`。增加一台设备及其所属账号；不覆盖已有设备，也不注册账号。

**请求参数（JSON 正文）**

| 参数 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备后台服务 | 选择业务版本，默认 `"1.0.0"`；重试保持不变 |
| `request_id` | string | 是 | 设备后台服务 | 自行生成本次新增编号；恢复同一操作沿用原值 |
| `mac` | string | 是 | 设备后台服务 | 从设备资料取得；六组冒号分隔十六进制字节，去首尾空白并转大写，如 `02:00:00:00:00:01` |
| `account_id` | string | 是 | 设备后台服务 | 从账号资料取得设备所属账号，1～80 UTF-8 字节，无控制字符、不自动裁剪；不是昵称 |

```json
{
  "version": "1.0.0",
  "request_id": "device-add-001",
  "mac": "02:00:00:00:00:01",
  "account_id": "account-a"
}
```

**成功响应：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "device-add-001",
  "code": "OK",
  "message": "设备已增加。",
  "data": {
    "mac": "02:00:00:00:00:01",
    "account_id": "account-a",
    "deleted": false
  },
  "error": null
}
```

| data 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `mac` | string | 必返 | 留言业务服务 | 回显规范化后的请求 MAC |
| `account_id` | string | 必返 | 留言业务服务 | 返回本次保存的所属账号，取自设备后台服务提交值，不新建账号 |
| `deleted` | boolean | 必返 | 留言业务服务 | 返回设备状态，新增成功为 false |

**专有错误**

| HTTP / code | 含义与处理 |
| --- | --- |
| 409 `DEVICE_ALREADY_EXISTS` | 已有有效设备；不覆盖，不自动转为修改 |

删除完成后重新增加使用新的 request_id。超时用原路径、原编号、原正文恢复，不能重新生成新增请求。

### 3.2 修改设备

`POST /v1/devices/update`。修改已有设备所属账号，MAC 不可修改，设备不存在时不自动新增。

**请求参数（JSON 正文）**

| 参数 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备后台服务 | 选择业务版本，默认 `"1.0.0"`；重试保持不变 |
| `request_id` | string | 是 | 设备后台服务 | 自行生成本次修改编号；恢复原修改沿用原值 |
| `mac` | string | 是 | 设备后台服务 | 从设备资料取得已有 MAC；不是新 MAC，六组冒号分隔十六进制字节，去首尾空白、转大写 |
| `account_id` | string | 是 | 设备后台服务 | 从账号资料取得修改后的所属账号，1～80 UTF-8 字节，无控制字符、不裁剪；不是原账号或昵称 |

```json
{
  "version": "1.0.0",
  "request_id": "device-update-001",
  "mac": "02:00:00:00:00:01",
  "account_id": "account-b"
}
```

**成功响应：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "device-update-001",
  "code": "OK",
  "message": "设备信息已修改。",
  "data": {
    "mac": "02:00:00:00:00:01",
    "account_id": "account-b",
    "deleted": false
  },
  "error": null
}
```

| data 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `mac` | string | 必返 | 留言业务服务 | 回显本次修改的规范化 MAC |
| `account_id` | string | 必返 | 留言业务服务 | 返回修改后保存的账号，取自设备后台服务提交值 |
| `deleted` | boolean | 必返 | 留言业务服务 | 成功为 false |

**专有错误**

| HTTP / code | 含义与处理 |
| --- | --- |
| 404 `DEVICE_NOT_FOUND` | 无有效设备；不新增，核对权威状态 |

换账号会使原连接、旧音频凭据和未完成上传失效，不迁移原账号的好友或留言。提交相同账号返回成功，不影响现有合法授权。超时按 2.4 节处理。

以该设备为固定目标的旧留言随归属代次变化失效，即使以后回到原账号也不恢复；账号级留言仍属于原账号，不自动转为指定其他设备。

### 3.3 删除设备

`POST /v1/devices/delete`。删除设备记录并撤销原访问资格，不删除账号、好友关系或已完成留言。

**请求参数（JSON 正文）**

| 参数 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备后台服务 | 选择业务版本，默认 `"1.0.0"`；重试保持不变 |
| `request_id` | string | 是 | 设备后台服务 | 自行生成本次删除编号；恢复原操作不变 |
| `mac` | string | 是 | 设备后台服务 | 从设备资料取得要删除的 MAC；六组冒号分隔十六进制字节，去首尾空白、转大写 |

```json
{
  "version": "1.0.0",
  "request_id": "device-delete-001",
  "mac": "02:00:00:00:00:01"
}
```

不传 account_id，传入视为未知字段。

**成功响应：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "device-delete-001",
  "code": "OK",
  "message": "设备已删除。",
  "data": {
    "mac": "02:00:00:00:00:01",
    "account_id": null,
    "deleted": true
  },
  "error": null
}
```

| data 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `mac` | string | 必返 | 留言业务服务 | 回显本次删除的规范化 MAC |
| `account_id` | null | 必返 | 留言业务服务 | 固定 null，不返回已删除的旧账号归属 |
| `deleted` | boolean | 必返 | 留言业务服务 | 成功为 true；不表示删除账号 |

后台凭据验证通过后，即使设备已不存在也返回成功，不报 DEVICE_NOT_FOUND。去重保证期限内重放已完成的旧删除只返回原处理结果，不删除后来重新增加的设备。

删除使该设备作为固定目标的旧留言失效；重新增加也不恢复旧指定留言，不转投同账号其他设备。

### 3.4 设备变更与重试说明

本节只适用于增加、修改、删除设备。后台不维护变更版本号，request_id 只用于识别同一次操作，不代表先后顺序。

| 场景 | 对接要求与结果 |
| --- | --- |
| 同一 MAC 连续变更 | 前一操作明确完成后再提交下一操作；不同 MAC 可独立处理 |
| 前一操作超时 | 按 2.4 节恢复原请求，未确定前不提交该 MAC 的后续变更 |
| 不同请求乱序到达 | 服务端按 MAC 串行处理，但无法判断后台原始顺序，不保证识别迟到旧请求 |
| 换账号、删除后重新增加 | 原连接、旧音频凭据及未完成上传失效；账号好友和已完成留言不迁移 |
| 同账号重复修改 | 返回成功，不使该设备现有合法授权失效 |
| 后台身份 | 验证后台凭据，不做账号或设备管理范围检查，不按首次管理来源永久绑定设备 |

后台无需维护设备变更版本号。换账号不修改历史留言昵称、不通知好友，已下载音频无法撤回。恢复旧请求仅返回原结果，不撤销后续已完成的变更。

## 4. 好友接口

同一对账号的添加、删除须按业务顺序提交，不区分 A→B 或 B→A。前一次请求结果不确定时，先按 2.4 节确认结果，不提交该账号对的下一次变更；不同账号对可独立处理。

### 4.1 建立好友关系

`POST /v1/friendships/add`。后台直接提交两个账号，本服务建立双方好友关系，不通过 MAC 添加，不处理目标发现、同名确认或昵称主数据。

**请求参数（JSON 正文）**

| 参数 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备后台服务 | 选择业务版本，默认 `"1.0.0"`；重试保持不变 |
| `request_id` | string | 是 | 设备后台服务 | 自行生成本次添加编号；恢复同一次添加保留原值 |
| `account_id` | string | 是 | 设备后台服务 | 从账号资料取得本机所属账号；1～80 UTF-8 字节，无控制字符、不裁剪 |
| `peer_account_id` | string | 是 | 设备后台服务 | 从已确认的好友信息取得对方账号，同上格式；不是对方 MAC 或昵称 |

```json
{
  "version": "1.0.0",
  "request_id": "friend-add-001",
  "account_id": "account-a",
  "peer_account_id": "account-b"
}
```

**成功响应：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "friend-add-001",
  "code": "OK",
  "message": "已建立好友关系。",
  "data": {
    "account_id": "account-a",
    "peer_account_id": "account-b",
    "status": "ADDED"
  },
  "error": null
}
```

| data 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` / `peer_account_id` | string | 均必返 | 留言业务服务 | 回显本次操作的两个账号，不重新分配账号 |
| `status` | string | 必返 | 留言业务服务 | 判定结果：ADDED 实际新增；ALREADY_FRIENDS 已是有效好友 |

**专有错误**

| HTTP / code | 含义与处理 |
| --- | --- |
| 400 `SELF` | 两个账号相同，不建立关系；核对两个账号 |

已有好友不是错误，返回 HTTP 200、`code=OK`、`data.status=ALREADY_FRIENDS`，message 为“双方已是好友。”，不重复通知。

实际新增（`status=ADDED`）后，向双方在线且已订阅的设备尽力发送通知；不等待设备确认，离线不补发。成功响应不代表设备已收到或播报。删后重新添加不恢复旧留言权限；重试按 2.4 节处理，不会重新建立后来已删除的关系。

### 4.2 删除好友关系

`POST /v1/friendships/remove`。从本机账号的好友列表移除对方，两个账号的方向不能对调。

**请求参数（JSON 正文）**

| 参数 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备后台服务 | 选择业务版本，默认 `"1.0.0"`；重试保持不变 |
| `request_id` | string | 是 | 设备后台服务 | 自行生成本次删除好友编号；恢复原操作沿用原值 |
| `account_id` | string | 是 | 设备后台服务 | 从账号资料取得执行删除的账号；1～80 UTF-8 字节，无控制字符、不裁剪 |
| `peer_account_id` | string | 是 | 设备后台服务 | 从已确认的好友信息取得被移除账号，同上格式；不是删除对方账号本身 |

```json
{
  "version": "1.0.0",
  "request_id": "friend-remove-001",
  "account_id": "account-a",
  "peer_account_id": "account-b"
}
```

**成功响应：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "friend-remove-001",
  "code": "OK",
  "message": "已删除该好友。",
  "data": {
    "account_id": "account-a",
    "peer_account_id": "account-b",
    "removed": true
  },
  "error": null
}
```

| data 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` / `peer_account_id` | string | 均必返 | 留言业务服务 | 回显本次执行删除和被移除的账号 |
| `removed` | boolean | 必返 | 留言业务服务 | 确认删除已提交，成功为 true，不表示对方收到通知 |

**专有错误**

| HTTP / code | 含义与处理 |
| --- | --- |
| 400 `SELF` | 两个账号相同，不操作 |
| 409 `NOT_FRIENDS` | 本机账号列表中已无对方；不改动其他关系 |

A 删除 B，仅从 A 列表移除 B，B 列表暂时保留 A；双方联系和旧留言访问权限失效，不向 B 通知删除。超时原样重试；去重期限内的旧删除只返回原处理结果，不删除后来重新建立的新关系。

### 4.3 查询好友列表

`GET /v1/friendships`。直接按 account_id 查询该账号的好友，不传设备 MAC，不依赖该账号是否有有效设备，不返回昵称或手机号。

**请求参数（URL 查询参数，无 JSON 正文）**

| 参数 | 位置 / 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `version` | 查询串 / string | 否 | 设备后台服务 | 选择业务版本，默认 `1.0.0`；翻页保持一致，不放 JSON 请求体 |
| `account_id` | 查询串 / string | 是 | 设备后台服务 | 从账号资料取得要查询的本机账号，1～80 UTF-8 字节，无控制字符、不裁剪；不是对方账号、MAC 或昵称 |
| `limit` | 查询串 / integer | 否 | 设备后台服务 | 自行选择单页条数，默认 50，范围 1～100；翻页保持一致 |
| `cursor` | 查询串 / string | 否 | 留言业务服务 | 从上次响应的 next_cursor 取得；首次省略，后续原样 URL 编码传回，不自行构造，不跨调用方、账号或查询条件复用 |

参数写在 URL 的 `?` 后，用 `&` 连接，不发送 JSON 正文。例如：

```http
GET /v1/friendships?version=1.0.0&account_id=account-a&limit=50 HTTP/1.1
Authorization: Bearer <backend_service_token>
```

后台凭据验证通过后，按传入的 account_id 查询，不另做账号查询范围授权。

**成功响应：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "friends-query-001",
  "code": "OK",
  "message": "已获取好友标识。",
  "data": {
    "account_id": "account-a",
    "friends": [
      { "account_id": "account-b", "mac": "02:00:00:00:00:02" }
    ],
    "next_cursor": ""
  },
  "error": null
}
```

| data 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `account_id` | string | 必返 | 留言业务服务 | 回显本次查询账号，与请求 account_id 一致，不从设备 MAC 推导 |
| `friends` | array<object> | 必返 | 留言业务服务 | 从好友关系查询本页结果，空为 []，每账号一项，按 account_id 升序 |
| `friends[].account_id` | string | 每项必返 | 留言业务服务 | 从已有好友关系取得，用于后续按账号操作，不是昵称 |
| `friends[].mac` | string 或 null | 每项必返 | 留言业务服务 | 从已有设备资料取得对方有效设备中 MAC 升序第一项；无设备为 null，不证明唯一设备或在线状态 |
| `next_cursor` | string | 必返 | 留言业务服务 | 生成分页游标；空字符串表示结束，非空供下次查询，不按本页数量判断 |

**专有错误**

| HTTP / code | 含义与处理 |
| --- | --- |
| 400 `INVALID_CURSOR` | 非法或跨调用方、账号、查询条件的游标；从第一页重新查询 |

分页不保证跨页一致快照。列表只表示本机账号仍保留的好友，不保证对方仍允许联系；发送时本服务继续复核权限。

**如何翻页**

首次不传 cursor；next_cursor 非空时原样作为下一次 cursor，并保持 version、account_id、limit 不变。仅 next_cursor 为空字符串表示结束，不按本页数量判断。账号无设备也可查询；无好友时 friends 为 `[]`，属于成功。

以下为后续页的请求示例，NEXT_CURSOR 使用上一次返回的非空 next_cursor：

```bash
curl --silent --show-error --include --get \
  "${BACKEND_API_BASE}/v1/friendships" \
  --header "Authorization: Bearer ${BACKEND_SERVICE_TOKEN}" \
  --data-urlencode "version=1.0.0" \
  --data-urlencode "account_id=account-a" \
  --data-urlencode "limit=50" \
  --data-urlencode "cursor=${NEXT_CURSOR}"
```

首页请求不添加 cursor 参数。使用 SDK 时同样由查询参数编码功能处理游标，不手工拼接。

## 5. 留言接口

### 5.1 申请发送留言

`POST /v1/message-batches`。检查目标、创建一次发送并返回上传授权；申请成功不代表音频已经发送。一次上传一份音频，可发送给账号或账号下的指定设备，batch_id 就是这次发送的编号。

**请求参数（JSON 正文）**

| 参数 | 类型 | 必填 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `version` | string | 否 | 设备后台服务 | 选择业务版本，默认 `"1.0.0"`；重试保持不变 |
| `request_id` | string | 是 | 设备后台服务 | 自行生成本次请求的跟踪编号；重新申请使用新编号，不作为发送申请去重键 |
| `sender_account_id` | string | 是 | 设备后台服务 | 从已确认的设备归属资料取得发送账号，1～80 UTF-8 字节，无控制字符、不裁剪；必须与 sender_mac 当前所属账号一致，不是昵称 |
| `sender_mac` | string | 是 | 设备后台服务 | 从设备资料取得实际录音设备 MAC，六组冒号分隔十六进制字节，去首尾空白、转大写；留言业务服务校验其当前归属与 sender_account_id 一致 |
| `sender_nickname` | string | 是 | 设备后台服务 | 从维护的昵称资料取得发送时快照，1～24 个 Unicode 码点，不全为空白、无控制字符，不用于身份或权限 |
| `targets` | array<object> | 是 | 设备后台服务 | 组装已确认的目标列表，1～50 项，按去重前数量检查；单发也传数组 |
| `targets[].account_id` | string | 每项是 | 设备后台服务 | 从已确认的好友信息取得接收账号，1～80 UTF-8 字节，无控制字符、不裁剪；指定设备时也必须传 |
| `targets[].receiver_mac` | string | 否 | 设备后台服务 | 指定该账号下唯一可接收、收听的设备；格式及规范化规则同 sender_mac。省略表示账号级留言；不能传 null 或空字符串 |

```json
{
  "version": "1.0.0",
  "request_id": "send-001",
  "sender_account_id": "account-a",
  "sender_mac": "02:00:00:00:00:01",
  "sender_nickname": "小星",
  "targets": [{"account_id": "account-b"}, {"account_id": "account-c"}]
}
```

上例为账号级留言。若只发给 account-b 下的一台设备，targets 改为：

```json
[
  {"account_id": "account-b", "receiver_mac": "02:00:00:00:00:02"}
]
```

不提交目标昵称、音频、时长或包参数。验证后台凭据后，校验发送设备有效且当前属于 sender_account_id；不一致时拒绝整个申请，不创建批次、不签发上传凭证，不返回设备实际所属账号。服务端不检查后台对该账号或设备的管理权限，也不自动替换账号。

**目标处理规则**

- 省略 receiver_mac：账号下符合权限的设备均可收到提醒和收听，共享本条留言的已听状态。
- 提交 receiver_mac：仅该设备可收到提醒和收听；后台负责确认目标设备，本服务校验其有效且属于目标账号，不要求在线。好友关系仍按账号检查。
- 按规范化后的 `(account_id, receiver_mac)` 去重，省略 MAC 作为账号范围，保留首次出现顺序。同账号可指定多台不同设备，每台生成独立 message_id、已听状态和保留期，共享一份音频。
- 同一申请不能对同账号混用账号范围和指定设备范围；此类请求及非法 receiver_mac 返回 HTTP 400、BAD_REQUEST，整次拒绝，不创建批次或凭证。1～50 项限制按去重前数量检查。
- 申请时保存有效指定设备的内部归属代次；上传受理及投递前复核。设备删除、换绑或删除重加后，旧指定目标失效，不转投其他设备，也不跟随设备到新账号。部分目标失效不影响其他有效目标。

发送账号通过校验后保存后台提交值；发送设备归属及代次同样在上传受理和提交前复核。每账号默认 50 条有效留言由两种范围共用，同账号不同指定设备的独立留言分别计数。

**至少一个有效目标：HTTP 200**

```json
{
  "version": "1.0.0",
  "request_id": "send-001",
  "code": "OK",
  "message": "留言发送申请已受理，等待音频上传。",
  "data": {
    "batch_id": "batch_001",
    "sender_mac": "02:00:00:00:00:01",
    "sender_account_id": "account-a",
    "state": "pending",
    "created_at": "2026-11-29T10:00:00+08:00",
    "results": [
      {"account_id": "account-b", "receiver_mac": null, "status": "pending", "code": "OK", "message": "等待上传。"},
      {"account_id": "account-c", "receiver_mac": null, "status": "failed", "code": "PEER_REMOVED", "message": "你已不在对方的好友列表中。"}
    ],
    "upload": {
      "method": "PUT",
      "url": "https://voice.example.com/v1/audio/uploads/batch_001",
      "token": "example-upload-token",
      "expires_at": "2026-11-29T10:03:00+08:00",
      "valid_for_seconds": 180,
      "processing_timeout_seconds": 60,
      "max_bytes": 2097152,
      "max_recording_seconds": 30,
      "content_type": "application/octet-stream"
    }
  },
  "error": null
}
```

| data 字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `batch_id` | string | 必返 | 留言业务服务 | 生成发送编号，最长 128 字节，不解析；关联本次上传授权与设备 HTTP 最终响应 |
| `sender_mac` | string | 必返 | 留言业务服务 | 回显规范化、绑定的实际发送设备 MAC |
| `sender_account_id` | string | 必返 | 留言业务服务 | 回显设备后台提交且通过设备归属校验的发送账号，不新建账号 |
| `state` | string | 必返 | 留言业务服务 | 固定 pending，表示本次新批次等待上传，不表示已发送 |
| `created_at` | string | 必返 | 留言业务服务 | 生成创建时间，RFC 3339 带时区，可含小数秒 |
| `results` | array<object> | 必返 | 留言业务服务 | 组装全部去重后目标的初步结果；每项字段见下表 |
| `upload` | object | 必返 | 留言业务服务 | 为本次新批次签发单次授权；本接口不恢复原上传信息 |
| `upload.method` | string | 必返 | 留言业务服务 | 指定上传方法，固定 PUT |
| `upload.url` | string | 同上 | 留言业务服务 | 生成本次完整上传地址，原样使用，不自行拼接 |
| `upload.token` | string | 同上 | 留言业务服务 | 签发不透明单次凭据，只放音频 Authorization，不记日志 |
| `upload.expires_at` | string | 同上 | 留言业务服务 | 计算最晚开始时间，不是上传完成截止时间 |
| `upload.valid_for_seconds` | integer | 同上 | 留言业务服务 | 返回签发时窗口，默认 180 秒，不从收到响应时重算 |
| `upload.processing_timeout_seconds` | integer | 同上 | 留言业务服务 | 返回合法受理后另计的总处理时限，默认 60 秒 |
| `upload.max_bytes` | integer | 同上 | 留言业务服务 | 返回整个文件上限，默认 2,097,152 字节，等于上限允许 |
| `upload.max_recording_seconds` | integer | 同上 | 留言业务服务 | 返回设备需控制的录音上限，当前 30 秒；不解析音频时长 |
| `upload.content_type` | string | 同上 | 留言业务服务 | 指定固定值 application/octet-stream，不表示已验证音频格式 |

| results 子字段 | 类型 | 返回条件 | 来源 | 说明 |
| --- | --- | --- | --- | --- |
| `results[].account_id` | string | 每项必返 | 留言业务服务 | 回显本项目标账号 |
| `results[].receiver_mac` | string 或 null | 每项必返 | 留言业务服务 | 指定设备返回规范化 MAC；账号范围返回 null。与 account_id 一起定位目标，不能只按账号匹配结果 |
| `results[].status` | string | 每项必返 | 留言业务服务 | 判定目标状态，申请时为 pending 或 failed；最终投递还可为 sent |
| `results[].code` | string | 每项必返 | 留言业务服务 | 生成稳定原因码，见下表，不能只看外层 OK |
| `results[].message` | string | 每项必返 | 留言业务服务 | 生成本项中文反馈，不解析文字恢复身份 |

同账号指定两台不同设备时，results 分别返回，例如：

```json
[
  {"account_id": "account-b", "receiver_mac": "02:00:00:00:00:02", "status": "pending", "code": "OK", "message": "等待上传。"},
  {"account_id": "account-b", "receiver_mac": "02:00:00:00:00:03", "status": "failed", "code": "TARGET_DEVICE_NOT_FOUND", "message": "指定设备不存在或已删除。"}
]
```

**错误与逐目标结果**

先判断 HTTP 和外层 code，再检查 results：200 / OK 表示至少一个目标通过初检，不表示音频已发送；422 / NO_VALID_TARGETS 表示没有可发送目标，不返回上传授权。申请成功后各项仍可能在实际投递时失去权限。

| 范围 | code | 含义与处理 |
| --- | --- | --- |
| HTTP 400 | `BAD_REQUEST` | sender_account_id 缺失、为 null、类型或格式错误；修正请求，不创建批次 |
| HTTP 404 | `DEVICE_NOT_FOUND` | 无有效发送设备归属；不创建批次 |
| HTTP 409 | `SENDER_ACCOUNT_MISMATCH` | 有效发送设备当前不属于 sender_account_id；不创建批次或签发凭证，核对设备归属同步后再申请，不自动改用其他账号 |
| HTTP 422 | `NO_VALID_TARGETS` | 所有目标无效；仅返回 data.results，无 batch_id、state、upload，不创建批次 |
| 逐目标 | `OK` | pending 仅通过初检；sent 才是实际投递成功 |
| 逐目标 | `SELF` | 目标是自己所属账号，不投递 |
| 逐目标 | `NOT_FRIENDS` | 无自己可见关系或目标不存在，不泄露账号是否存在 |
| 逐目标 | `PEER_REMOVED` | 对方已移除自己 |
| 逐目标 | `RELATION_CHANGED` | 申请后关系版本变化，删后重加不恢复旧批次权限 |
| 逐目标 | `TARGET_DEVICE_NOT_FOUND` | 指定设备无有效归属；核对后台同步资料，不自动改发账号 |
| 逐目标 | `TARGET_DEVICE_ACCOUNT_MISMATCH` | 指定设备当前不属于目标账号；不返回实际归属，核对后重新申请 |
| 逐目标 | `TARGET_DEVICE_CHANGED` | 初检通过后指定设备被删除、换绑或删除重加，原归属代次失效；本目标不投递 |

逐目标先检查账号好友权限，再检查指定设备，避免向无联系权限的目标返回设备资料。初检失败项不在上传时重新启用；原有效指定设备在上传阶段失效统一使用 TARGET_DEVICE_CHANGED。

全部目标无效时，响应示例为 HTTP 422：

```json
{
  "version": "1.0.0",
  "request_id": "send-rejected-001",
  "code": "NO_VALID_TARGETS",
  "message": "没有可发送留言的目标。",
  "data": {
    "results": [
      {"account_id": "account-c", "receiver_mac": null, "status": "failed", "code": "PEER_REMOVED", "message": "你已不在对方的好友列表中。"}
    ]
  },
  "error": {
    "details": {}
  }
}
```

上传地址默认签发后 180 秒内开始使用；受理后另计 60 秒处理时限，不因前一窗口到期截断。以本次 upload 返回的时限和文件上限为准。超时未完成则失败，成功投递后才通知接收方。

**提交申请后没收到返回结果怎么办**

例如：后台提交了 `request_id=send-001` 的发送申请，服务端已创建申请，但返回上传地址时断网，后台没收到结果。此时不能认定申请失败。

可用新的 request_id 和相同业务参数重新申请；服务端按当前归属和好友权限检查，通过后创建新批次、重新计算上传有效期，不返回原地址。即使复用 send-001 也不恢复原结果。后台只转交选定的一组上传信息，忽略其余迟到响应；原批次未上传则超时失败，两个批次都成功上传则产生两次留言。

设备后台取得上传信息后，不查询上传进度或最终结果。本服务自行按超时规则处理未完成批次；设备根据上传 HTTP 最终响应提示结果，异常响应与断线处理见[设备端接口文档](device-api.md)。

调用示例（变量由部署资料配置，不启用自动重试或凭据调试日志）：

```bash
curl --silent --show-error --include \
  --request POST "${BACKEND_API_BASE}/v1/message-batches" \
  --header "Authorization: Bearer ${BACKEND_SERVICE_TOKEN}" \
  --header "Content-Type: application/json" \
  --data '{"version":"1.0.0","request_id":"send-001","sender_account_id":"account-a","sender_mac":"02:00:00:00:00:01","sender_nickname":"小星","targets":[{"account_id":"account-b"}]}'
```
