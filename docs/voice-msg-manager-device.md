# 好友关系与语音留言：manager-api 与设备端对接文档

本文档基于当前仓库（`main/manager-api` 与 `main/xiaozhi-server`）的实际代码实现整理，面向**设备固件开发**与**服务端联调人员**，定义好友关系与语音留言业务中 **设备端 ↔ `xiaozhi-server` ↔ `manager-api`** 的完整对接协议、字段映射、状态码及异常处理规则。

---

## 1. 对接边界与相关文档分工

在完整语音留言链路中，共有四个参与方：**设备端（ESP32）**、**语音通信服务（`xiaozhi-server`）**、**管理后台（`manager-api`）**、**外部留言业务服务**。

### 1.1 通道与安全边界

1. **设备端不直接调用 `manager-api` 内部接口**：设备端复用已有的 `xiaozhi-server` WebSocket 长连接（握手 Header 携带 `Device-Id`），通过自定义 JSON 文本帧（`type = "voice_msg"`）、语音对话 Function Call（`send_voice_message`）以及下行 TTS Opus 音频流完成交互。
2. **`xiaozhi-server` 代理访问 `manager-api`**：`xiaozhi-server` 通过内部 HTTP 接口 `/xiaozhi/device/voice-msg/**` 请求 `manager-api`，使用服务端密钥 `Authorization: Bearer <server.secret>` 鉴权。
3. **后台凭据严格隔离**：留言业务服务的后台 Bearer Token（`voice_message.token`）仅保存在 `manager-api` 内部请求留言业务服务时使用，不会出现在 `/config/server-base`、日志或任何下发给设备的报文中；设备端仅在发起留言时收到单次有效的 `upload` 上传凭据。

### 1.2 配套文档索引

| 文档 | 覆盖边界 |
| --- | --- |
| **本文档**（`voice-msg-manager-device.md`） | 设备端 ↔ `xiaozhi-server`（WebSocket / Function Call / TTS）↔ `manager-api`（内部 HTTP 接口、昵称匹配、解绑清理） |
| [`voice-msg-device-api.md`](./voice-msg-device-api.md) | 设备端直接对接**外部留言业务服务**的 MQTT（`message.available` 提醒、`message.play` 申请收听）与音频 HTTP `PUT` 上传 / `GET` 下载 |
| [`voice-msg-backend-api.md`](./voice-msg-backend-api.md) | `manager-api` 对接**外部留言业务服务**的 HTTPS 接口（`/v1/friendships/*`、`/v1/message-batches`） |
| [`voice-msg-ws-protocol.md`](./voice-msg-ws-protocol.md) | 设备端与 `xiaozhi-server` 之间的 `voice_msg` WebSocket 报文速查简表 |

---

## 2. 前置系统参数配置（`manager-api`）

部署联调前，需在智控台「参数管理」（对应数据库 `sys_params` 表，变更集 `202612021900.sql`）完成以下配置：

| 参数编码 (`param_code`) | 类型 | 默认值 | 说明 |
| --- | --- | --- | --- |
| `voice_message.enabled` | `boolean` | `true` | 好友关系与语音留言总开关；设为 `false` 时关闭插件下发并跳过解绑清理 |
| `voice_message.base_url` | `string` | `""` | 外部留言业务服务根地址，例如 `https://voice.example.com`（末尾斜杠自动兼容） |
| `voice_message.token` | `string` | `""` | `manager-api` 调用留言业务服务的后台 `Bearer` 凭据（对 `xiaozhi-server` 和设备不可见） |
| `voice_message.timeout_ms` | `number` | `5000` | `manager-api` 单次请求留言业务服务的读取超时毫秒数（有效范围强制收敛在 `1000 ~ 15000`，连接超时固定 `3000ms`） |

**智能体工具自动下发规则（`ConfigServiceImpl.applyVoiceMessageDefault`）**：
- 当 `voice_message.enabled = true` 且 `voice_message.base_url` 非空时，`manager-api` 在下发智能体模型配置（`/config/agent-models`）时自动向开启函数调用的智能体注入 `send_voice_message` 和 `remove_voice_message_friend`。存量与新建智能体无需手动勾选。
- 当开关关闭或 `voice_message.base_url` 为空时，自动移除这两个工具。

---

## 3. 公共约定

### 3.1 设备身份与 MAC 地址规范化

- **本机 MAC 来源**：设备建立 WebSocket 连接时必须在握手 Header 中携带 `Device-Id: <本机MAC>`。`xiaozhi-server` 始终从当前连接上下文（`conn.device_id` 或 `conn.headers["device-id"]`）获取发起设备 MAC，不信任 JSON 载荷伪造的发起方 MAC。
- **MAC 格式兼容与规范化**：`manager-api`（`VoiceMsgClient.normalizeMac`）支持 `02:00:00:00:00:01`、`02-00-00-00-00-01` 或 `020000000001` 输入，内部统一规范化为大写冒号分隔格式 **`XX:XX:XX:XX:XX:XX`**。非法格式直接按 `BAD_REQUEST` 拒绝或过滤。

### 3.2 账号映射与设备昵称决策规则

- **账号标识（`account_id`）**：取设备在 `ai_device` 表绑定的用户主键 `String.valueOf(device.getUserId())`（UTF-8 长度 `1~80` 字节）。未绑定 `userId` 的设备无法加好友或发留言。
- **昵称解析优先级（`VoiceMsgServiceImpl` + `VoiceMsgClient.normalizeNicknameOrFallback`）**：
  1. 优先读取设备绑定智能体（`ai_agent`）的主人称呼 `AgentServiceImpl.resolveOwnerTitle(agent)`；
  2. 若未绑定智能体或主人称呼为空，自动回退为 **`"尾号为" + mac后两位小写 + "的设备"`**（例如 MAC `02:00:00:00:00:AB` 兜底为 `"尾号为ab的设备"`）；
  3. 剔除所有控制字符并按 Unicode 码点截断在 **`1~24` 个字符**以内。

可在智控台的「角色配置」中编辑助手昵称下方的「主人称呼」，保存后用于助手对用户的称呼和好友昵称匹配。留空保存可清除该称呼。

角色介绍用 `{{owner_title}}` 引用主人称呼，设备加载角色配置时替换为实际称呼。留空时，设备跳过自动生成的称呼段落，自定义正文中的变量替换为“用户”。

### 3.3 `request_id` 规范

- 允许字符：`A-Z`、`a-z`、`0-9`、`.`、`_`、`-`，长度 `1~80`（正则 `^[A-Za-z0-9._-]{1,80}$`）。
- 设备端上报合法 `request_id` 时，`xiaozhi-server` 在回执帧中原样回显，`manager-api` 也会复用或派生该 `request_id` 调用留言业务服务以保证端到端幂等；若未传或包含非法字符，`manager-api` 自动生成带业务前缀的安全 UUID。

### 3.4 `manager-api` 内部接口鉴权与统一外层响应

`xiaozhi-server` 调用 `manager-api` 的请求规范：
- **基础路径**：`{manager-api.url}/device/voice-msg/...`（默认部署 context-path 为 `/xiaozhi`，即完整路径形如 `http://127.0.0.1:8002/xiaozhi/device/voice-msg/...`）
- **鉴权头**：`Authorization: Bearer <server.secret>`（由 `ShiroConfig` 中 `/device/voice-msg/** -> server` 过滤器校验）
- **超时控制**：`xiaozhi-server` 侧单次超时设为总计 `10s`（连接超时 `3s`），不做长耗时退避重试，避免阻塞语音交互。
- **统一外层 `Result<T>` 包装**：

```json
{
  "code": 0,
  "msg": "success",
  "data": {
    "code": "OK",
    "message": "...",
    "shouldBroadcast": true
  }
}
```

> 说明：外层 `code == 0` 仅代表内部 HTTP 调用成功；具体业务成败以 `data.code` 为准。

### 3.5 WebSocket `voice_msg` 文本帧与直接 TTS 下放机制

- **WebSocket 文本帧公共结构**：设备与 `xiaozhi-server` 双向均使用 `type = "voice_msg"`，通过 `action` 区分具体动作；服务端下行帧自动附带当前 `session_id`（若存在）。
- **直接 TTS 播报机制（`speak_direct_text`）**：
  - 加好友结果与接收留言提醒均**不经过大模型改写**，直接按当前设备绑定智能体的角色音色合成语音；
  - **刚唤醒建连保护**：若设备刚连上 WebSocket、`conn.tts`（或 E2E 会话）仍在异步初始化，服务端最多等待 **`3s`** 就绪后再下发音频；
  - **普通语音模式**：服务端依次下发 `{"type": "stt", "text": "<播报内容>"}` -> `{"type": "tts", "state": "start"}` -> `{"type": "tts", "state": "sentence_start", "text": "<播报内容>"}` -> 二进制 Opus 音频帧 -> `{"type": "tts", "state": "stop"}`；
  - **E2E 端到端实时语音模式**：当 `conn.ete_active == true` 时，直接调用实时会话 `session.speak_now(text)` 播报。

---

## 4. 场景一：近场加好友对接

### 4.1 交互流程

1. 两台（或多台）设备通过碰一碰/近场发现拿到对方设备 MAC 列表；
2. 发起设备通过已连接的 WebSocket 向 `xiaozhi-server` 发送 `type = "voice_msg", action = "add_friends"`；
3. `xiaozhi-server` 从连接上下文提取本机 `callerMac`，调用 `manager-api` 的 `POST /device/voice-msg/friends/add`；
4. `manager-api` 校验本机与目标设备绑定状态，解析目标设备 `userId` 与初始昵称，按目标账号 `peer_account_id` 去重后调用外部留言服务 `POST /v1/friendships/add`（自动处理重试与幂等）；
5. `xiaozhi-server` 先向发起设备发送 `action = "add_friends_result"` JSON 回执帧；当 `shouldBroadcast == true` 且 `message` 非空时，紧接着直接下放 TTS 语音播报。

### 4.2 设备端 ↔ `xiaozhi-server`（WebSocket 协议）

#### 4.2.1 设备上行请求（设备 -> `xiaozhi-server`）

```json
{
  "type": "voice_msg",
  "action": "add_friends",
  "request_id": "friend-req-001",
  "macs": [
    "02:00:00:00:00:02",
    "03:00:00:00:00:03"
  ]
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | `string` | 是 | 固定为 `"voice_msg"` |
| `action` | `string` | 是 | 固定为 `"add_friends"` |
| `request_id` | `string` | 否 | 请求幂等号（建议设备生成并传入，重试时保持不变，`1~80` 位安全字符） |
| `macs` | `string[]` | 是 | 待添加好友的对端设备 MAC 列表，至少包含 1 个非空字符串 |

#### 4.2.2 服务端下行回执（`xiaozhi-server` -> 设备）

```json
{
  "type": "voice_msg",
  "action": "add_friends_result",
  "session_id": "a1b2c3d4",
  "request_id": "friend-req-001",
  "code": "OK",
  "message": "你已添加小蓝为好友。",
  "data": {
    "results": [
      {
        "peer_account_id": "20",
        "mac": "02:00:00:00:00:02",
        "nickname": "小蓝",
        "code": "OK",
        "status": "ADDED",
        "message": "你已添加小蓝为好友。"
      }
    ]
  }
}
```

| 字段 | 类型 | 必返 | 说明 |
| --- | --- | --- | --- |
| `type` | `string` | 是 | `"voice_msg"` |
| `action` | `string` | 是 | `"add_friends_result"` |
| `session_id` | `string` | 连接有会话时返回 | 当前 WebSocket 会话 ID |
| `request_id` | `string` | 请求传入时回显 | 原样回显设备上报的 `request_id` |
| `code` | `string` | 是 | 汇总业务码（见 4.4 节状态码表） |
| `message` | `string` | 是 | 汇总中文提示文本（可能为空字符串 `""`，如静默错误或幂等重放） |
| `data.results` | `array` | 正常返回时存在 | 每个目标账号或未绑定设备的逐项处理结果 |

### 4.3 `xiaozhi-server` ↔ `manager-api`（内部 HTTP 接口）

- **接口路径**：`POST /device/voice-msg/friends/add`
- **请求体（`VoiceMsgAddFriendsDTO`）**：

```json
{
  "callerMac": "02:00:00:00:00:01",
  "macs": ["02:00:00:00:00:02", "03:00:00:00:00:03"],
  "requestId": "friend-req-001"
}
```

- **响应 `data`（`VoiceMsgAddFriendsVO`）**：

```json
{
  "code": "OK",
  "message": "你已添加小蓝、土豆为好友。",
  "shouldBroadcast": true,
  "results": [
    {
      "peer_account_id": "20",
      "mac": "02:00:00:00:00:02",
      "nickname": "小蓝",
      "code": "OK",
      "status": "ADDED",
      "message": "你已添加小蓝为好友。"
    }
  ]
}
```

**`manager-api` 关键处理细节**：
1. **同账号多设备去重**：若 `macs` 中有多台设备归属同一个 `userId`（`peer_account_id`），只会调用一次留言服务 `POST /v1/friendships/add`；去重时优先选用配置了明确 `owner_title` 的设备称呼。
2. **子请求幂等号派生**：单目标时直接复用安全化后的 `requestId`；多目标时派生为 `{requestId}-1`、`{requestId}-2`（自动截断保持 `<= 80` 字符），保证整批重试时每个子请求依然严格幂等。
3. **自动重试**：`VoiceMsgClient` 对网络超时、`429 RATE_LIMITED`（优先遵循响应头 `Retry-After`）、`503 SERVICE_UNAVAILABLE`、`409 REQUEST_IN_PROGRESS`、`503 COMMIT_UNCERTAIN` 最多自动重试 2 次（退避 `1s`、`2s`，总重试预算 `8s`），重试复用同一 `request_id`。

### 4.4 加好友状态码与语音播报规则

| `code` | 触发场景 | `shouldBroadcast` | 播报 `message` 规则 |
| --- | --- | --- | --- |
| `OK`（首次成功） | 至少 1 个目标返回 `ADDED` 或 `ALREADY_FRIENDS` | `true` | 单目标优先用留言服务返回文案；多目标自动合并，如 `"你已添加小蓝、土豆为好友。"`，同名合并为 `"你已添加两位昵称为小蓝的好友。"`，已是好友拼接 `"xx已经是你的好友了。"` |
| `OK`（全部幂等重放） | 所有目标均命中留言服务 `Idempotent-Replayed: true` | `false` | `""`（只回传 JSON 回执，**不重复播放 TTS**） |
| `SELF` | 目标设备与本机属于同一账号（且无其他成功目标） | `true` | `"不能加自己为好友。"` |
| `CALLER_UNBOUND` | 发起设备不存在或未绑定 `userId` | `true` | `"本机尚未绑定账号，暂时不能添加好友。"` |
| `TARGET_UNBOUND` | 所有目标 MAC 均未注册或未绑定账号（部分未绑定时在 `results` 单项记 `TARGET_UNBOUND`，其余正常添加） | `true` | `"未找到可添加的已绑定设备。"` |
| `COMMIT_UNCERTAIN` | 网络异常、超时或留言服务返回 `COMMIT_UNCERTAIN` / `REQUEST_IN_PROGRESS` | `true` | `"现在还确认不了结果。"` |
| `SERVICE_DISABLED` | `voice_message.enabled=false` 或未配置 `base_url` | `true` | `"留言功能暂未开启。"` |
| `CONFIG_ERROR` / `INTEGRATION_ERROR` | 后台配置口令缺失/鉴权失败/参数冲突等内部对接错误 | `false` | `""`（静默记录告警日志，不向用户播报技术错误） |
| `BAD_REQUEST` | `macs` 为空、非数组或 MAC 格式非法 | `false` | 设备收到回执 `message`（如 `"参数不合法"` / `"待添加设备MAC列表不能为空"`），不播报 TTS |
| `FAILED` | 其他业务拒绝 | `true` | 留言服务返回提示或兜底 `"添加好友失败，请稍后再试。"` |

---

## 5. 场景二：发送语音留言对接（支持单人及多人同时发留言）

### 5.1 交互流程

1. 用户对设备说出语音指令（例如：“给小蓝发留言”、“给小蓝和土豆留个言”）；
2. `xiaozhi-server` 大模型原生触发工具调用 `send_voice_message(nicknames=["小蓝", "土豆"])`；
3. `send_voice_message` 插件从连接上下文取本机 `senderMac`，调用 `manager-api` 的 `POST /device/voice-msg/messages/prepare`；
4. `manager-api` 执行编排：
   - 查询本机账号 `sender_account_id` 与发送者昵称 `sender_nickname`；
   - 调用一次留言服务 `GET /v1/friendships?account_id={sender_account_id}` 拉取好友列表（含加好友时快照 `nickname_at_friendship_creation`）；
   - 批量查询所有好友名下当前绑定的**全部最新设备 MAC** 以及所有智能体**最新 `owner_title`**；
   - 对每个口述昵称通过 `NicknamePhoneticMatcher` 执行四级同音/模糊音匹配；
   - 一个称呼匹配到多个好友账号时，返回 `CONFIRM_REQUIRED`。设备保持普通对话，播报可区分的手机号后四位，用户可回答“尾号 0123”或“取消”。给多人留言时，逐个确认有歧义的称呼，已找到的其他收件人一并保留；
   - 将所有匹配成功好友名下的全部最新设备汇总为单次批次的 `targets`（按 `(account_id, receiver_mac)` 保序去重，上限 `50` 台设备），调用一次留言服务 `POST /v1/message-batches`；
5. 若批次创建成功并返回有效 `upload` 授权：
   - `xiaozhi-server` **先**通过 WebSocket 向发起设备发送 `type = "voice_msg", action = "upload_auth"` JSON 文本帧（携带 `batch_id`、`results` 和单次 `upload` 凭据）；
   - **同时**工具返回 `ActionResponse(action=Action.RESPONSE, response=message)`，由框架直接合成下放 TTS 语音提示（不触发二次大模型推理）；
6. **设备端后续动作**：发起设备收到 `upload_auth` 后（建议在 TTS 提示播报完毕后进入留言录音态），录制单份音频并在 `upload.expires_at` 过期前，直接向 `data.upload.url` 发起 **`HTTP PUT`** 上传原始音频字节（请求头携带 `Authorization: Bearer <data.upload.token>` 与 `Content-Type: application/octet-stream`，详见 [`voice-msg-device-api.md` 第 6 节](./voice-msg-device-api.md)）。多人留言共用同一 `batch_id` 与单次上传，留言服务会自动分发给批次内所有通过检查的目标设备。

### 5.2 语音触发与 Function Call 规范（`send_voice_message`）

- 首轮由大模型提取 `nicknames: string[]`，插件清理空白并保序去重。进入待确认后，`xiaozhi-server` 直接从下一轮语音转写校验尾号，支持阿拉伯数字和逐位口述数字。
- 每轮确认有效期为 60 秒，状态保存在当前设备连接中。尾号无效时重新提示，用户说“取消”或改说其他指令会结束本次确认。尾号相同或未绑定手机号的候选无法用尾号选择。若没有任何可区分的尾号，本次操作取消，可用其他可辨认的好友称呼重新发起。
- **零侵入日常对话延迟**：工具 Schema 固定极简且在连接生命周期内静态缓存，保证每轮对话 KV Prefix Cache 稳定命中，不影响日常闲聊 `direct_answer` 流式首包速度。

### 5.3 `xiaozhi-server` ↔ `manager-api`（内部 HTTP 接口）

- **接口路径**：`POST /device/voice-msg/messages/prepare`
- **请求体（`VoiceMsgPrepareSendDTO`）**：

```json
{
  "senderMac": "02:00:00:00:00:01",
  "nicknames": ["小兰", "土豆"]
}
```

- **待确认响应**：`code = "CONFIRM_REQUIRED"` 时，内部 `data` 包含 `senderAccountId`、`resolved`（已确定称呼到账号，未命中值为空字符串）和 `choices`（待确认称呼到候选数组）。每个候选提供 `accountId`、`nickname`、`phoneSuffix`，无尾号时为空字符串。
- **确认请求**：复用原来的 `senderMac` 和 `nicknames`，添加 `confirmedSenderAccountId` 和 `selectedAccounts`，后者合并 `resolved` 与用户选中的称呼到账号，覆盖原请求中的全部称呼。后台重新查询当前好友列表、核对发送设备归属及已选好友。已选好友无法再次匹配时中止本次请求并提示重试。

- **成功响应 `data`（`VoiceMsgPrepareSendVO`）**：

```json
{
  "code": "OK",
  "message": "你可以给小蓝、土豆发送这条留言了。",
  "shouldBroadcast": true,
  "data": {
    "batch_id": "batch_0123456789abcdef0123456789abcdef",
    "sender_account_id": "10",
    "sender_mac": "02:00:00:00:00:01",
    "state": "pending",
    "created_at": "2026-12-03T10:00:00+08:00",
    "results": [
      {
        "account_id": "20",
        "receiver_mac": "02:00:00:00:00:02",
        "status": "pending",
        "code": "OK",
        "message": "可以给对方发留言。"
      },
      {
        "account_id": "30",
        "receiver_mac": "02:00:00:00:00:03",
        "status": "pending",
        "code": "OK",
        "message": "可以给对方发留言。"
      }
    ],
    "upload": {
      "method": "PUT",
      "url": "https://voice.example.com/v1/audio/uploads/batch_0123456789abcdef0123456789abcdef",
      "token": "upload-single-use-token",
      "content_type": "application/octet-stream",
      "expires_at": "2026-12-03T10:03:00+08:00",
      "valid_for_seconds": 180,
      "processing_timeout_seconds": 60,
      "max_bytes": 2097152,
      "max_recording_seconds": 30
    }
  }
}
```

### 5.4 同音/近音昵称匹配规则（`NicknamePhoneticMatcher`）

每个好友的候选称呼集合同时包含：
1. **初始昵称快照**：加好友时写入留言业务服务的 `nickname_at_friendship_creation`；
2. **最新主人称呼**：好友 `userId` 名下所有绑定设备关联智能体及名下智能体的最新 `owner_title`（改名后立刻生效，且优先将最新称呼作为播报展示名）。

每个好友账号取各个称呼中的最高分，阈值为 **`0.75`**。有精确或同音匹配时，保留所有分数达到 `0.95` 的账号。只有近音或模糊匹配时，保留最高分并列的账号。多个候选需要确认，即使其中一个昵称与转写字形完全一致。

| 等级 | 分值 | 匹配条件与覆盖场景 |
| --- | --- | --- |
| 第 1 级 | `1.00` | 文本规范化后忽略大小写精确一致 |
| 第 2 级 | `0.95` | 汉字转无声调全拼完全一致（覆盖同音异字，如 ASR 将“小蓝”识别为“小兰”、“张三”识别为“张山”） |
| 第 3 级 | `0.90` | 中文常见模糊音归一后全拼一致（支持多音字组合，覆盖平翘舌 `zh/ch/sh <-> z/c/s`、前后鼻音 `an/en/in <-> ang/eng/ing`、鼻边音 `n <-> l`、唇齿音 `fu <-> hu`，如“小陈/小程”、“小刘/小牛”） |
| 第 4 级 | `0.75 ~ 0.89` | 双字符及以上包含关系，或多音节全拼/模糊音编辑距离相似度 `>= 0.75`；低于 `0.75` 严格拒识，防止串发给无关好友 |

### 5.5 `xiaozhi-server` → 设备端（WebSocket `upload_auth` 下行帧）

仅当 `manager-api` 返回 `code == "OK"` 且包含有效 `data.upload` 对象时，`xiaozhi-server` 向发起设备下发以下文本帧：

```json
{
  "type": "voice_msg",
  "action": "upload_auth",
  "session_id": "a1b2c3d4",
  "code": "OK",
  "message": "你可以发送这条留言了。",
  "data": {
    "batch_id": "batch_0123456789abcdef0123456789abcdef",
    "sender_account_id": "10",
    "sender_mac": "02:00:00:00:00:01",
    "state": "pending",
    "created_at": "2026-12-03T10:00:00+08:00",
    "results": [
      {
        "account_id": "20",
        "receiver_mac": "02:00:00:00:00:02",
        "status": "pending",
        "code": "OK",
        "message": "可以给对方发留言。"
      }
    ],
    "upload": {
      "method": "PUT",
      "url": "https://voice.example.com/v1/audio/uploads/batch_0123456789abcdef0123456789abcdef",
      "token": "upload-single-use-token",
      "content_type": "application/octet-stream",
      "expires_at": "2026-12-03T10:03:00+08:00",
      "valid_for_seconds": 180,
      "processing_timeout_seconds": 60,
      "max_bytes": 2097152,
      "max_recording_seconds": 30
    }
  }
}
```

**设备固件处理要点**：
1. 校验 `data.upload.url`、`data.upload.token`、`data.upload.max_bytes`、`data.upload.max_recording_seconds`；
2. 等待当前下行 TTS 提示语（`tts.stop`）播放完成后再开启麦克风录制留言音频，避免把设备自己的提示音录进去；
3. 按 `data.upload.method`（`PUT`）直传音频字节至 `data.upload.url`，**不要**把留言音频发回 `xiaozhi-server` 对话流；
4. 若校验未通过（如无好友、未找到该昵称、目标无设备或配额超限），服务端**不会发送 `upload_auth` 帧**，仅通过 TTS 播报原因，设备保持常规对话状态即可。

### 5.6 发留言状态码与语音播报规则

| `code` | 是否下发 `upload_auth` | 触发条件与播报 `message` 规则 |
| --- | --- | --- |
| `OK` | **是** | 至少 1 台目标设备状态为 `pending`。<ul><li>单好友全设备通过：优先使用留言服务返回 `message`（如 `"你可以发送这条留言了。"`）</li><li>多好友全部通过：`"你可以给小蓝、土豆发送这条留言了。"`</li><li>部分好友通过、部分好友全部设备被拒：`"可以给小蓝留言。土豆这次收不到。"`</li><li>同一好友名下仅部分设备可收：追加 `"部分设备这次收不到。"`</li><li>同时存在本地未匹配昵称或无设备好友时自动追加：`"没有找到好友阿强。"` / `"大壮当前没有可用设备。"`</li></ul> |
| `CONFIRM_REQUIRED` | 否 | 有多个候选，继续普通对话，等待用户确认 |
| `SELECTION_CHANGED` | 否 | 设备归属或好友候选有变化，请重新发起操作 |
| `NO_FRIENDS` | 否 | 当前账号好友列表为空 -> `"你还没有添加好友，暂时不能发留言。"` |
| `NO_MATCHED_TARGETS` | 否 | 口述昵称全部未匹配到好友，或匹配到的好友名下均无绑定设备 -> `"没有在你的好友里找到阿强。"` / `"土豆当前没有可用设备，暂时无法发送留言。"` |
| `TOO_MANY_TARGETS` | 否 | 匹配到的好友名下绑定设备总数超过 `50` 台 -> `"一次最多只能向50台设备发送留言，请减少接收人后再试。"` |
| `NO_VALID_TARGETS` | 否 | 留言服务返回 `422 NO_VALID_TARGETS`（所有目标设备均被拒）-> 播报留言服务返回的 `message`（兜底 `"你的留言暂时发不出去。"`） |
| `SENDER_UNBOUND` | 否 | 发起设备未注册或未绑定账号 -> `"本机尚未绑定账号，暂时不能发留言。"` |
| `COMMIT_UNCERTAIN` | 否 | 网络异常或留言服务超时不确定 -> `"现在还确认不了结果。"` |
| `SERVICE_DISABLED` | 否 | 留言开关未开启或未配地址 -> `"留言功能暂未开启。"` |
| `CONFIG_ERROR` / 其他错误 | 否 | 留言服务不可用或配置异常 -> `"留言服务暂不可用，请稍后再试。"` |

### 5.7 语音删除好友

用户说“删除好友小蓝”时，`remove_voice_message_friend` 调用 `POST /device/voice-msg/friends/remove`，每次操作支持一位好友。内部请求与待确认响应沿用 5.3 节，`nicknames` 只有一个元素。唯一命中时回复“确认删除”即可。多个候选时，回复唯一的手机号后四位即确认删除该好友。

确认后，`manager-api` 向留言业务服务提交本机所属 `account_id` 和选中的 `peer_account_id`，从发起方列表单向移除好友。删除结果通过 TTS 播报。设备沿用普通对话流程，删除操作与设备解绑独立。详见 [删除好友关系](./voice-msg-backend-api.md#32-删除好友关系)。

---

## 6. 场景三：接收留言设备的预留 TTS 播报与口头收听衔接

当接收设备从外部留言业务服务 MQTT（`voice/devices/{MAC}/events`）收到 `type = "message.available"` 提醒，或设备端完成音频上传后需要借用当前角色音色播报服务端提示文本时，可通过本预留接口请求 `xiaozhi-server` 直接下放 TTS 音频，并注入会话上下文。

> 注：本场景由 `xiaozhi-server` 直接完成 TTS 合成与会话记忆写入，无需额外往返请求 `manager-api`。

### 6.1 交互与收听衔接流程

1. 接收设备收到 MQTT `message.available`（例如 `message = "你有来自小星的2条留言，是否收听？"`，携带 `messages[]` 列表）；
2. 若设备当时未连接语音 WebSocket，先按正常流程建连，随后发送 `type = "voice_msg", action = "tts_broadcast"`；
3. `xiaozhi-server` 等待 TTS 就绪（最长 `3s`），直接用当前角色音色下放该 `text` 的 TTS 音频流，并返回 `action = "tts_broadcast_result"` 回执；
4. 若 `record_dialogue = true`（默认开启），`xiaozhi-server` 将播报文本与提取出的非敏感留言摘要（`message_id`、`sender_nickname`、`sender_account_id`）作为 `assistant` 消息写入当前会话 `conn.dialogue`；
5. 设备播报完毕后进入聆听态，用户口头说“收听”、“播放小星的留言”时，大模型即可从上下文中准确取得对应的 `message_id` 并调用设备端本地 MCP 工具；设备端再向留言服务 MQTT 发布 `message.play` 获取下载地址并 `HTTP GET` 播放音频。

### 6.2 设备上行请求（设备 -> `xiaozhi-server`）

```json
{
  "type": "voice_msg",
  "action": "tts_broadcast",
  "request_id": "tts-req-001",
  "text": "你有来自小星的1条留言，是否收听？",
  "record_dialogue": true,
  "data": {
    "messages": [
      {
        "message_id": "msg_b_001",
        "sender": {
          "account_id": "20",
          "sender_nickname": "小星"
        }
      }
    ]
  }
}
```

| 字段 | 类型 | 必填 | 说明 |
| --- | --- | --- | --- |
| `type` | `string` | 是 | 固定为 `"voice_msg"` |
| `action` | `string` | 是 | 固定为 `"tts_broadcast"` |
| `request_id` | `string` | 否 | 请求编号，回执原样返回 |
| `text` | `string` | 是 | 待直接合成播报的中文提示语（自动剔除控制字符，最长截断为 `500` 字符） |
| `record_dialogue` | `boolean` | 否 | 默认 `true`。设为 `true` 时写入当前会话 `dialogue`；纯状态播报无需上下文衔接时可传 `false` |
| `data.messages` | `array` | 否 | 收到留言提醒时附带的留言元信息列表（最多提取前 `10` 条）。同时兼容嵌套结构 `item.sender.{account_id, sender_nickname}`（对齐 `voice-msg-device-api.md`）与扁平结构 `item.{sender_account_id, sender_nickname}` |

### 6.3 服务端下行回执（`xiaozhi-server` -> 设备）

```json
{
  "type": "voice_msg",
  "action": "tts_broadcast_result",
  "session_id": "a1b2c3d4",
  "request_id": "tts-req-001",
  "code": "OK",
  "message": "已提交播报"
}
```

| `code` | 含义 | 说明 |
| --- | --- | --- |
| `OK` | 已提交 TTS 合成下发 | TTS 队列入队（或 E2E `speak_now`）成功，音频帧将紧随其后下发 |
| `BAD_REQUEST` | 参数错误 | `text` 缺失、非字符串或剔除控制字符后为空 |
| `TTS_UNAVAILABLE` | 语音合成未就绪 | 等待 `3s` 后 `conn.tts` 仍未初始化完成 |

> 补充：若设备上报了未知的 `action`（既不是 `add_friends` 也不是 `tts_broadcast`），服务端返回 `{"type": "voice_msg", "action": "error", "request_id": "...", "code": "BAD_REQUEST", "message": "不支持的 voice_msg action"}`。

---

## 7. 场景四：设备解绑清理（语音解绑 + 智控台解绑）

设备无需为留言服务单独开发解绑接口，复用现有解绑链路即可由 `manager-api` 自动完成留言业务服务的设备级清理。

### 7.1 双触发入口

| 触发方式 | 调用链路 | 挂载位置 |
| --- | --- | --- |
| **设备语音解绑** | 用户说“解绑设备” -> `xiaozhi-server` 调 `POST /device/voice-activation/unbind` -> `VoiceActivationService.unbind(macAddress)` | 在 `portal_lite` 技能解绑成功后、本地 `releaseActivatedDevice` 删除设备记录前执行 `voiceMsgService.cleanupOnUnbind(userId, mac)` |
| **智控台手动解绑** | 控制台调用 `POST /device/unbind` -> `DeviceServiceImpl.unbindDevice(userId, deviceId)` | 在设备归属权限校验通过后、本地 `baseDao.delete` 删除设备记录前执行 `voiceMsgService.cleanupOnUnbind(userId, macAddress)` |

### 7.2 清理语义与一致性保护

1. **仅清理设备态、保留账号好友关系**：`manager-api` 调用留言业务服务 `POST /v1/friendships/remove` 时**仅传 `account_id` + `unbind_mac`**（不传 `peer_account_id`）。留言服务立即撤销该 MAC 的 MQTT 会话、待上传/待下载音频凭据及历史未听留言，但保留该用户账号与其他好友账号之间的好友关系；同一用户换绑新设备后无需重新加好友。
2. **未启用环境无感放行**：若 `voice_message.enabled = false` 或 `voice_message.base_url` 未配置，`cleanupOnUnbind` 直接跳过，不影响未部署留言服务的环境正常解绑。
3. **失败阻断防脏数据**：当留言服务已启用但返回鉴权错误（`UNAUTHORIZED`）、限流（`RATE_LIMITED`）或网络不可达（`SERVICE_UNAVAILABLE` / `COMMIT_UNCERTAIN`）时，`manager-api` 抛出 `RenException` 阻断本地设备记录删除（语音解绑入口同时恢复原 `onboardingStatus`），避免本地已删但留言服务残留旧绑定会话。

---

## 8. 固件联调自查清单

1. **握手头必带 `Device-Id`**：确保 WebSocket 建连 Header 中的 `Device-Id` 与设备连接留言服务 MQTT 的 `Client ID` 使用同一本机 MAC（连接 MQTT 时必须转为大写冒号格式 `XX:XX:XX:XX:XX:XX`）。
2. **区分 JSON 回执与 TTS 结束时机**：
   - `add_friends_result` 与 `upload_auth` 文本帧通常先于或并发于 TTS 音频帧到达；
   - 发留言场景收到 `upload_auth` 后，务必等待本轮提示语 `tts.stop` 播报完毕再启动麦克风录制留言内容。
3. **幂等 `request_id` 复用**：设备在弱网下重发同一笔 `add_friends` 时应复用相同的 `request_id`，服务端检测到 `Idempotent-Replayed` 后只回执 `add_friends_result`、不会重复触发语音播报。
4. **收听留言优先传 `data.messages`**：收到 MQTT `message.available` 请求 `tts_broadcast` 时，建议把通知中的 `messages` 数组一并放入 `data.messages`（无需过滤额外字段，服务端只会提取 `message_id`、`sender_nickname`、`account_id`），这样用户紧接着说“播放”或“先听小星那条”时大模型能精准定位 `message_id`。

---

## 9. 核心实现代码索引

| 模块 | 文件路径 | 职责说明 |
| --- | --- | --- |
| `manager-api` | [`src/main/resources/db/changelog/202612021900.sql`](../main/manager-api/src/main/resources/db/changelog/202612021900.sql) | `voice_message.*` 系统参数初始化脚本 |
| `manager-api` | [`src/main/java/xiaozhi/modules/config/service/impl/ConfigServiceImpl.java`](../main/manager-api/src/main/java/xiaozhi/modules/config/service/impl/ConfigServiceImpl.java) | 留言和删除好友工具自动注入与 `voice_message.token` 隔离 |
| `manager-api` | [`src/main/java/xiaozhi/modules/voicemsg/controller/VoiceMsgInternalController.java`](../main/manager-api/src/main/java/xiaozhi/modules/voicemsg/controller/VoiceMsgInternalController.java) | 内部接口 `/device/voice-msg/friends/add`、`/device/voice-msg/friends/remove` 和 `/device/voice-msg/messages/prepare` |
| `manager-api` | [`src/main/java/xiaozhi/modules/voicemsg/service/impl/VoiceMsgServiceImpl.java`](../main/manager-api/src/main/java/xiaozhi/modules/voicemsg/service/impl/VoiceMsgServiceImpl.java) | 加删好友、收件人确认、单人/多人发留言与解绑清理 |
| `manager-api` | [`src/main/java/xiaozhi/modules/voicemsg/matcher/NicknamePhoneticMatcher.java`](../main/manager-api/src/main/java/xiaozhi/modules/voicemsg/matcher/NicknamePhoneticMatcher.java) | 初始昵称快照 + 最新 `owner_title` 四级同音/模糊音匹配器 |
| `manager-api` | [`src/main/java/xiaozhi/modules/voicemsg/client/VoiceMsgClient.java`](../main/manager-api/src/main/java/xiaozhi/modules/voicemsg/client/VoiceMsgClient.java) | 外部留言服务 HTTPS 客户端（参数规范化、受控重试、幂等与脱敏） |
| `manager-api` | [`src/main/java/xiaozhi/modules/device/service/VoiceActivationService.java`](../main/manager-api/src/main/java/xiaozhi/modules/device/service/VoiceActivationService.java) / [`DeviceServiceImpl.java`](../main/manager-api/src/main/java/xiaozhi/modules/device/service/impl/DeviceServiceImpl.java) | 语音解绑与智控台解绑双入口接入 `cleanupOnUnbind` |
| `xiaozhi-server` | [`core/handle/textHandler/voiceMsgMessageHandler.py`](../main/xiaozhi-server/core/handle/textHandler/voiceMsgMessageHandler.py) | WebSocket `type="voice_msg"`（`add_friends` / `tts_broadcast`）消息处理器 |
| `xiaozhi-server` | [`core/handle/voice_msg_helper.py`](../main/xiaozhi-server/core/handle/voice_msg_helper.py) | 下行 JSON 帧封装、直接 TTS 播报（含 3s 就绪等待与 E2E 兼容）及上下文记录 |
| `xiaozhi-server` | [`plugins_func/functions/send_voice_message.py`](../main/xiaozhi-server/plugins_func/functions/send_voice_message.py) | 留言和删除好友工具、语音确认及 `upload_auth` 下发 |
| `xiaozhi-server` | [`config/manage_api_client.py`](../main/xiaozhi-server/config/manage_api_client.py) | `add_voice_msg_friends` 与 `prepare_voice_message` 客户端封装 |
