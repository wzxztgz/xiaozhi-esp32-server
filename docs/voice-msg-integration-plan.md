# 好友关系与语音留言对接实现方案

> 概述：在当前项目中完成与外部留言业务服务及设备固件的端到端对接，涵盖系统参数化配置、WebSocket 加好友与 TTS 播报、支持单人及多人同时发留言的同音模糊匹配与上传授权转发、接收留言设备的预留 TTS 播报接口，以及语音和智控台双入口设备解绑清理，全程独立模块化拆分且零侵入现有对话响应感优化。

## 1. 范围与设计原则

- **职责边界**：仅实现当前仓库（`main/manager-api` 与 `main/xiaozhi-server`）对外部「留言业务服务」和「设备端」的对接与编排，不实现留言业务服务本身，也不调用下游 MCP 服务接口（`portal_lite` / `server_mcp`）。
- **纯 Function Call 识别昵称 & 零侵入每轮对话响应**：
  - **不做任何关键字匹配或正则切分**：不在 `receiveAudioHandle.py`、`intentHandler.py`、`e2e/bridge.py` 等每轮必经路径增加任何关键字/正则拦截，也不在工具内部按“和/跟/与”等关键字拆分字符串（避免误判日常对话或破坏含此类汉字的昵称），100% 由大模型原生 `function_call` 提取 `nicknames: list[str]`。
  - **保障每一轮对话首包延迟（TTFT / TTFA）**：
    1. 工具 Schema 保持极简（约 80 Tokens）且在连接生命周期内**完全静态**，由 `ToolManager._cached_function_descriptions` 一次性缓存，绝不在每轮对话动态拉取好友列表或改写工具描述，保证大模型 `tools + system + few-shot` 的 KV 前缀缓存（Prefix Cache）稳定命中；
    2. 主对话链路的 `direct_answer` 流式边生成边送 TTS、首句标点切分、`PcmSilenceTrimmer` 静音裁剪与 `AudioRateController` 控速均保持零改动、零前置钩子；
    3. 命中 `send_voice_message` 时返回 `Action.RESPONSE` 直接送入 TTS 播报，跳过 `depth=1` 二次 LLM 请求；未启用或未配置留言服务地址时，不向智能体注入该工具定义。
- **凭据安全隔离**：留言业务服务的后台凭据（`voice_message.token`）仅保存在 `manager-api` 侧调用留言服务时使用，严禁写入日志或下发给设备端；仅将 `POST /v1/message-batches` 签发的单次 `upload` 授权原样转发给发起设备。

## 2. 端到端交互数据流

```mermaid
sequenceDiagram
    participant Dev as ESP32_Device
    participant WS as xiaozhi_server
    participant API as manager_api
    participant VMS as Voice_Message_Service

    rect
    Note over Dev,VMS: 场景1: 加好友阶段
    Dev->>WS: WebSocket JSON (type=voice_msg, action=add_friends, macs)
    WS->>API: POST /device/voice-msg/friends/add
    API->>API: 查 ai_device 与 ai_agent(userId, ownerTitle, mac兜底昵称)
    API->>VMS: POST /v1/friendships/add (Bearer后台凭据, 幂等request_id)
    VMS-->>API: 200 OK (ADDED / ALREADY_FRIENDS, message)
    API-->>WS: 汇总播报 message 与结果
    WS-->>Dev: WebSocket JSON 结果回执 + 直接下放 TTS 音频播报 message
    end

    rect
    Note over Dev,VMS: 场景2: 发留言阶段 (支持单人或多人同时发留言, function_call)
    Dev->>WS: 用户语音 "给小蓝和土豆发留言"
    WS->>WS: LLM function_call 触发 send_voice_message(nicknames)
    WS->>API: POST /device/voice-msg/messages/prepare (senderMac + nicknames[])
    API->>VMS: GET /v1/friendships?account_id=senderUserId
    VMS-->>API: friends (account_id + nickname_at_friendship_creation)
    API->>API: 查所有好友最新 owner_title 与全部最新设备 MAC, 逐个昵称做拼音/模糊匹配并汇总去重 targets
    API->>VMS: POST /v1/message-batches (sender + 多好友全部最新设备 targets)
    VMS-->>API: 200 OK (batch_id, upload, results, message)
    API-->>WS: 返回 upload 授权数据与合并播报 message
    WS-->>Dev: WebSocket JSON (type=voice_msg, action=upload_auth, data)
    WS-->>Dev: Action.RESPONSE 直接下放 TTS 音频播报 message
    end

    rect
    Note over Dev,VMS: 场景3: 接收留言设备 TTS 播报 (预留接口)
    VMS-->>Dev: MQTT message.available (message="你有来自小星的2条留言，是否收听？")
    Dev->>WS: WebSocket JSON (type=voice_msg, action=tts_broadcast, text, data)
    WS->>WS: 等待 TTS 就绪, 写入 dialogue 上下文(供后续用户确认收听关联设备端 MCP)
    WS-->>Dev: WebSocket JSON 回执 + 直接下放 TTS 音频流播报 text
    end

    rect
    Note over Dev,VMS: 场景4: 设备解绑阶段 (语音解绑 + 智控台解绑)
    API->>VMS: POST /v1/friendships/remove (account_id + unbind_mac)
    VMS-->>API: 200 OK (unbound=true)
    API->>API: 删除本地设备绑定与通讯录缓存
    end
```

## 3. 系统参数与数据库迁移 (`manager-api`)

不写死任何外部服务地址与口令，新增 Liquibase 迁移脚本供智控台「参数管理」动态配置：

- 新增 [`main/manager-api/src/main/resources/db/changelog/202612021900.sql`](../main/manager-api/src/main/resources/db/changelog/202612021900.sql) 并在 [`main/manager-api/src/main/resources/db/changelog/db.changelog-master.yaml`](../main/manager-api/src/main/resources/db/changelog/db.changelog-master.yaml) 末尾追加 `changeSet`（沿用幂等 `INSERT ... SELECT ... WHERE NOT EXISTS`，序号接续 `668` 之后）：
  - `id=669`：`voice_message.enabled`（`boolean`，默认 `'true'`，`param_type=1`）— 好友与语音留言功能开关。
  - `id=670`：`voice_message.base_url`（`string`，默认 `''`，`param_type=1`）— 留言业务服务根地址（如 `https://voice.example.com`）。
  - `id=671`：`voice_message.token`（`string`，默认 `''`，`param_type=1`）— 留言业务服务后台 Bearer 凭据。
  - `id=672`：`voice_message.timeout_ms`（`number`，默认 `'5000'`，`param_type=1`）— 单次请求留言业务服务超时毫秒数。
- 在 [`main/manager-api/src/main/java/xiaozhi/modules/config/service/impl/ConfigServiceImpl.java`](../main/manager-api/src/main/java/xiaozhi/modules/config/service/impl/ConfigServiceImpl.java) 的 `getAgentModels` 中参照 `applyWeatherDefault(pluginParams)` 增加 `applyVoiceMessageDefault(pluginParams)`：
  - 当 `voice_message.enabled=true` 且 `voice_message.base_url` 非空时，自动向开启意图识别的智能体 `plugins` 注入 `send_voice_message` 和 `remove_voice_message_friend`，存量与新建智能体无需手工勾选。关闭或未配地址时移除这两个工具。

## 4. `manager-api` 独立模块设计 (`xiaozhi.modules.voicemsg`)

新建独立业务包 `main/manager-api/src/main/java/xiaozhi/modules/voicemsg/`，与现有设备/激活代码解耦：

### 4.1 留言服务 HTTP 客户端 (`VoiceMsgClient`)
- 文件：[`main/manager-api/src/main/java/xiaozhi/modules/voicemsg/client/VoiceMsgClient.java`](../main/manager-api/src/main/java/xiaozhi/modules/voicemsg/client/VoiceMsgClient.java)
- 对接 [`docs/voice-msg-backend-api.md`](./voice-msg-backend-api.md) 全部公共规范：
  - 统一请求头 `Authorization: Bearer <voice_message.token>`，POST 传 `Content-Type: application/json`（使用 `BufferingClientHttpRequestFactory` 附带 `Content-Length`，超时独立受 `voice_message.timeout_ms` 控制，不使用全局 30s 阻塞语音链路）。
  - 参数规范化：MAC 去空白转大写 `XX:XX:XX:XX:XX:XX`；昵称剔除控制字符并裁剪在 `1~24` 个 Unicode 码点内；`request_id` 限制在 `1~80` 个安全 ASCII 字符。
  - 重试与幂等（严格遵循接口文档 2.4 节）：
    - 仅对网络超时/连接异常，或响应码为 `RATE_LIMITED`（429，读取 `Retry-After` 头等待）、`SERVICE_UNAVAILABLE`（503）、`REQUEST_IN_PROGRESS`（409）、`COMMIT_UNCERTAIN`（503）执行最多 2 次自动重试（间隔 1s、2s，总耗时预算不超过 8s）。
    - `POST /v1/friendships/add` 与 `POST /v1/friendships/remove` 重试时**严格复用原 `request_id` 与原请求体**；识别响应头 `Idempotent-Replayed: true` 标记。
    - `BAD_REQUEST`、`UNAUTHORIZED`、`SELF`、`NOT_FRIENDS`、`NO_VALID_TARGETS` 等确定性状态不重试，直接返回结构化结果。
    - 日志脱敏：禁止记录后台 `token` 与返回体中的 `upload.token`。

### 4.2 同音/近音昵称匹配器 (`NicknamePhoneticMatcher`)
- 在 [`main/manager-api/pom.xml`](../main/manager-api/pom.xml) 引入轻量零传递依赖库 `com.belerweb:pinyin4j:2.5.1`。
- 文件：[`main/manager-api/src/main/java/xiaozhi/modules/voicemsg/matcher/NicknamePhoneticMatcher.java`](../main/manager-api/src/main/java/xiaozhi/modules/voicemsg/matcher/NicknamePhoneticMatcher.java)
- 候选昵称池构建：对好友列表中每个 `friend.account_id`：
  - 加入建立好友时的初始快照 `nickname_at_friendship_creation`（非空时）；
  - 查询该 `userId` 名下所有设备关联 `ai_agent` 的最新称呼（复用 `AgentServiceImpl.resolveOwnerTitle(agent)`），全部加入该好友的候选称呼集合。
- 分级匹配打分（取单个好友所有候选称呼的最高分）：
  - 第 1 级（`1.00`）：文本规范化后精确相等。
  - 第 2 级（`0.95`）：无声调全拼完全一致（解决同音异字，如“小蓝/小兰”、“张山/张三”）。
  - 第 3 级（`0.90`）：中文语音常见模糊音归一后全拼一致（平翘舌 `zh/ch/sh <-> z/c/s`、前后鼻音 `an/en/in <-> ang/eng/ing`、鼻边音 `n <-> l`、唇齿音 `f <-> h`）。
  - 第 4 级（`0.75 ~ 0.89`）：文本包含关系或拼音编辑距离相似度 `>= 0.75`（处理多音字或尾字微偏；低于 `0.75` 判定未匹配，避免误投递）。

### 4.3 业务场景编排 (`VoiceMsgServiceImpl` 与内部 Controller)
- 在 [`main/manager-api/src/main/java/xiaozhi/modules/device/service/DeviceService.java`](../main/manager-api/src/main/java/xiaozhi/modules/device/service/DeviceService.java) 及 `DeviceServiceImpl` 新增批量查询辅助方法 `listByUserIds(Collection<Long> userIds)` 与 `listByMacAddresses(Collection<String> macs)`，避免循环 N+1 查库。
- 新建 [`main/manager-api/src/main/java/xiaozhi/modules/voicemsg/service/impl/VoiceMsgServiceImpl.java`](../main/manager-api/src/main/java/xiaozhi/modules/voicemsg/service/impl/VoiceMsgServiceImpl.java)：
  - **场景 1：加好友 (`addFriends(callerMac, targetMacs, requestId)`)**
    - 校验发起设备 `callerDevice` 存在且已绑定 `userId`（作为 `account_id`）。
    - 批量查出 `targetMacs` 对应的 `DeviceEntity`（取 `userId`、`macAddress`、`agentId`）及对应 `AgentEntity`。
    - 初始昵称决策：优先取目标设备关联智能体的 `AgentServiceImpl.resolveOwnerTitle(agent)`；若为空，则使用基于 MAC 的默认昵称 `"尾号为" + mac后两位小写 + "的设备"`（与通讯录 `DeviceAddressBookServiceImpl` 保持一致）。
    - 按 `peer_account_id` 去重逐个调用 `POST /v1/friendships/add`。
    - 播报文本生成：单目标直接返回响应 `message`（若 `Idempotent-Replayed: true` 标记 `shouldBroadcast=false` 防止重复播报）；多目标按接口文档 3.1 节规则合并成功昵称（如「你已添加小蓝、土豆为好友。」，同名合并为「你已添加两位昵称为小蓝的好友。」）；对接/网络不确定时返回「现在还确认不了结果。」。
  - **场景 2：发留言准备 (`prepareSendMessage(senderMac, targetNicknames)`) — 支持单人及多人同时发留言**
    - 查发起设备 `senderDevice` 获取 `sender_account_id`、规范化 `sender_mac`，并解析本机智能体 `owner_title` 作为 `sender_nickname`（空则兜底 `"尾号为xx的设备"`）。
    - 一次调 `GET /v1/friendships` 获取当前账号好友列表；若 `friends` 为空，直接返回无需转发授权、播报 `message="你还没有添加好友，暂时不能发留言。"`。
    - 一次性批量查询所有好友 `userId` 当前绑定的全部最新 `DeviceEntity` 及各自关联 `AgentEntity` 的最新 `owner_title`。
    - 对 `targetNicknames` 逐个匹配好友，保留同名及同音的所有账号，没有同音候选时保留分数最高的账号（含并列）。出现多个候选时返回 `CONFIRM_REQUIRED`，由语音服务用手机号后四位逐个确认，确认前不调用批次接口。后台收到所选账号后重新核对当前设备归属及好友匹配结果，再按以下结果处理：
      1. `matchedWithDevices`：匹配成功且名下有绑定设备的好友（按 `account_id` 去重，记录本次交互确认的展示昵称）；
      2. `matchedWithoutDevices`：匹配成功但当前名下无任何绑定设备的好友；
      3. `unmatchedNicknames`：在好友列表中未匹配到的称呼。
    - 若 `matchedWithDevices` 为空（全部未找到或均无设备），不调留言服务，直接返回 `upload=null` 及组合提示（如 `"没有在你的好友里找到阿强。"` 或 `"土豆当前没有可用设备，暂时无法发送留言。"`）。
    - 将所有 `matchedWithDevices` 好友名下的**全部最新绑定设备**汇总为一次批次的 `targets`（按规范化 `(account_id, receiver_mac)` 保序去重；若总设备数超过接口上限 `50`，返回明确超限提示），发起单次 `POST /v1/message-batches`。
    - 处理返回与多人播报合成（严格对齐 [`docs/voice-msg-backend-api.md`](./voice-msg-backend-api.md) 4.1 节）：
      - `200 / OK`：返回完整 `data`（含 `batch_id`、`upload`、`results`）供转发给设备端；播报 `message` 优先基于响应 `message` 及 `data.results`（按 `account_id` 聚合，同一好友不重复念；区分全部通过、部分好友/部分设备通过），若同时存在本地过滤出的 `unmatchedNicknames` 或 `matchedWithoutDevices`，在播报末尾补齐说明（例如 `"可以给小蓝留言。没有找到好友阿强。"` 或 `"可以给小蓝留言。土豆这次收不到。"`）。
      - `422 / NO_VALID_TARGETS` 或其他业务失败：`upload` 为空，仅返回友好的播报 `message`（如响应的 `"你的留言暂时发不出去。"`）。
  - **场景 3：设备解绑清理 (`cleanupOnUnbind(userId, macAddress)`)**
    - 若 `voice_message.enabled` 为 `false` 或 `voice_message.base_url` 未配置，记录日志并直接放行，不影响未部署留言服务的环境。
    - 已配置时，使用解绑前的 `account_id = String.valueOf(userId)` 与规范化大写 `unbind_mac`，调用 `POST /v1/friendships/remove`（仅传 `account_id` + `unbind_mac`，清理该设备的旧会话、音频授权和旧留言，保留账号级好友关系）。
    - 错误处理与技能服务解绑对齐：参数/鉴权/连接失败抛出 `RenException` 阻止脏解绑（与 `VoiceActivationService.unbind` 中 `portal_lite` 逻辑一致）。
    - 挂载到两处解绑入口：
      1. [`main/manager-api/src/main/java/xiaozhi/modules/device/service/VoiceActivationService.java`](../main/manager-api/src/main/java/xiaozhi/modules/device/service/VoiceActivationService.java) 的 `unbind(String macAddress)`（在 `portal_lite` 解绑成功后、本地 `releaseActivatedDevice` 删除前执行，异常时同样恢复 `onboardingStatus`）。
      2. [`main/manager-api/src/main/java/xiaozhi/modules/device/service/impl/DeviceServiceImpl.java`](../main/manager-api/src/main/java/xiaozhi/modules/device/service/impl/DeviceServiceImpl.java) 的 `unbindDevice(Long userId, String deviceId)`（在权限校验通过后、本地 `baseDao.delete` 前执行）。
  - **场景 4：删除好友 (`removeFriend`)**。用户按昵称发起，唯一命中时说“确认删除”，多个候选时报手机号后四位。确认后调用 `POST /v1/friendships/remove`，传入 `account_id` 和 `peer_account_id`，单向删除好友关系。
- 新建内部接口控制器 [`main/manager-api/src/main/java/xiaozhi/modules/voicemsg/controller/VoiceMsgInternalController.java`](../main/manager-api/src/main/java/xiaozhi/modules/voicemsg/controller/VoiceMsgInternalController.java)：
  - `POST /device/voice-msg/friends/add`
  - `POST /device/voice-msg/friends/remove`
  - `POST /device/voice-msg/messages/prepare`
- 在 [`main/manager-api/src/main/java/xiaozhi/modules/security/config/ShiroConfig.java`](../main/manager-api/src/main/java/xiaozhi/modules/security/config/ShiroConfig.java) 注册 `filterMap.put("/device/voice-msg/**", "server");`（仅允许 `xiaozhi-server` 凭 `server.secret` 访问，不加 `@RequiresPermissions`）。

## 5. `xiaozhi-server` 模块设计

### 5.1 `ManageApiClient` 接口封装
- 在 [`main/xiaozhi-server/config/manage_api_client.py`](../main/xiaozhi-server/config/manage_api_client.py) 新增两个异步调用方法（设置紧凑超时，避免继承默认 30s×6 次重试拖慢语音反馈）：
  - `add_voice_msg_friends(caller_mac: str, target_macs: list[str], request_id: str | None = None)` -> `POST /device/voice-msg/friends/add`
  - `prepare_voice_message(sender_mac: str, nicknames: list[str])` -> `POST /device/voice-msg/messages/prepare`

### 5.2 独立音频与下行帧辅助模块 (`core/handle/voice_msg_helper.py`)
- 新建 [`main/xiaozhi-server/core/handle/voice_msg_helper.py`](../main/xiaozhi-server/core/handle/voice_msg_helper.py)，集中封装设备 WebSocket JSON 下发与直接 TTS 播报：
  - `send_voice_msg_event(conn, action: str, **payload)`：发送 `{"type": "voice_msg", "action": action, "session_id": conn.session_id, ...}`。
  - `speak_direct_text(conn, text: str, dialogue_context: str | None = None, record_dialogue: bool = True)`：供场景 1 加好友结果与接收留言设备预留 TTS 接口共用：
    - 兼容设备刚从空闲态收到 MQTT `message.available` 唤醒建连的场景：若 `conn.tts`（或 E2E 会话）仍在后台初始化，最多异步等待 `3s` 就绪后再下发，防止刚连上 WebSocket 即丢播报。
    - 若连接处于 E2E 模式（`conn.ete_active` 且 `conn.e2e_bridge.session` 就绪），调用 `await conn.e2e_bridge.session.speak_now(text)`；
    - 否则重置 `conn.client_abort = False`、生成新 `conn.sentence_id`，发送 `send_stt_message(conn, text)`，向 `conn.tts.tts_text_queue` 依次入队 `SentenceType.FIRST` -> `tts_one_sentence(TEXT)` -> `SentenceType.LAST` 直接合成下发 Opus 音频流（不经过 LLM）。
    - 当 `record_dialogue=True` 时，将播报文本（及可选的留言摘要上下文 `dialogue_context`，如 `message_id` 与 `sender_nickname` 映射说明）写入 `conn.dialogue`，确保设备播报完「你有来自小星的2条留言，是否收听？」自动进入拾音后，用户回答「收听/播放」时模型能准确衔接上下文并调用设备端本地 MCP 收听工具。

### 5.3 WebSocket `voice_msg` 消息处理器（场景 1 加好友 + 预留接收留言 TTS 播报接口）
- 在 [`main/xiaozhi-server/core/handle/textMessageType.py`](../main/xiaozhi-server/core/handle/textMessageType.py) 增加 `VOICE_MSG = "voice_msg"`。
- 新建 [`main/xiaozhi-server/core/handle/textHandler/voiceMsgMessageHandler.py`](../main/xiaozhi-server/core/handle/textHandler/voiceMsgMessageHandler.py) 并注册到 [`main/xiaozhi-server/core/handle/textMessageHandlerRegistry.py`](../main/xiaozhi-server/core/handle/textMessageHandlerRegistry.py)，按 `action` 分发两类设备端上行指令（均通过 `asyncio.create_task` 异步处理，不阻塞 WebSocket 读循环）：
  - **动作 1：`action = "add_friends"`（场景 1 加好友）**
    - 设备上报报文：
      ```json
      {
        "type": "voice_msg",
        "action": "add_friends",
        "request_id": "friend-req-001",
        "macs": ["02:00:00:00:00:02"]
      }
      ```
    - 调用 `ManageApiClient.add_voice_msg_friends`，向设备回传 `action="add_friends_result"` JSON 回执，并在 `shouldBroadcast=True` 且 `message` 非空时调用 `speak_direct_text(conn, message)` 下放音频播报。
  - **动作 2：`action = "tts_broadcast"`（预留：收到留言提醒等场景的设备主动请求 TTS 播报接口）**
    - 设备端在收到留言业务服务 MQTT `message.available`（或上传音频完成需语音提示）时，通过 WebSocket 发送：
      ```json
      {
        "type": "voice_msg",
        "action": "tts_broadcast",
        "request_id": "tts-req-001",
        "text": "你有来自小星的2条留言，是否收听？",
        "record_dialogue": true,
        "data": {
          "messages": [
            {
              "message_id": "msg_b_001",
              "sender_account_id": "account-a",
              "sender_nickname": "小星"
            }
          ]
        }
      }
      ```
      （其中 `text` 为必填待播报文本，`request_id`、`record_dialogue`、`data` 均为可选字段；若携带 `data.messages`，服务端仅将其中的非敏感标识如 `message_id`、`sender_account_id`、`sender_nickname` 作为助手系统上下文写入当前会话 `conn.dialogue`，方便用户紧接着口头确认收听时模型准确把对应 `message_id` 传给设备侧 MCP。）
    - 服务端校验 `text` 非空（裁剪控制字符并限制合理长度），调用 `speak_direct_text` 使用当前设备绑定的角色音色直接下发 TTS 音频流，并回传 `{"type": "voice_msg", "action": "tts_broadcast_result", "request_id": "...", "code": "OK"}`（若 `text` 为空或 TTS 未就绪则返回对应错误码回执）。

### 5.4 发留言与删除好友的 `function_call` 插件 (`send_voice_message.py`)
- [`main/xiaozhi-server/plugins_func/functions/send_voice_message.py`](../main/xiaozhi-server/plugins_func/functions/send_voice_message.py) 由 `loadplugins.py` 扫描注册。标准 `function_call` 与 E2E 原生工具调用发起请求，待确认时由语音服务直接处理下一轮转写。
  - `send_voice_message(nicknames)` 发起留言，`remove_voice_message_friend(nickname)` 发起删除。两个工具均为 `ToolType.SYSTEM_CTL`。
  - 极简静态 Schema 设计（保障每轮 LLM 前缀缓存命中与 `direct_answer` 判别速度）：
    - 参数：`nicknames`（`type: "array"`, `items: {"type": "string"}`, `required: ["nicknames"]`），完全由大模型通过语义理解提取单人或多人称呼列表（如“给小蓝发留言” -> `["小蓝"]`，“给小蓝和土豆留个言” -> `["小蓝", "土豆"]`），不做关键字正则切分，仅对数组元素做首尾空白清理与空值过滤。
    - 描述：控制在 2~3 句精炼边界说明——仅当用户明确要求给某人/某几人“发留言/留个言/发语音消息”时调用，日常闲聊直接走 `direct_answer`，实时语音连线走 `call_device`。
  - 执行逻辑：
    1. 取当前连接本机 MAC（`conn.device_id` 或 `conn.headers.get("device-id")`），向 `/device/voice-msg/messages/prepare` 或 `/device/voice-msg/friends/remove` 提交初次请求。需要确认时，在当前连接中保存候选和已确定的好友，收齐选择后提交所选账号。
    2. 当返回结果包含有效 `upload` 授权时，先通过 WebSocket 向设备端发送下行 JSON 帧（同一次多人留言共用同一 `batch_id` 与单次 `upload` 授权，设备只录音并 PUT 上传一份音频）：
       ```json
       {
         "type": "voice_msg",
         "action": "upload_auth",
         "session_id": "...",
         "code": "OK",
         "message": "你可以发送这条留言了。",
         "data": {
           "batch_id": "batch_...",
           "sender_account_id": "...",
           "sender_mac": "02:00:00:00:00:01",
           "state": "pending",
           "created_at": "...",
           "results": [...],
           "upload": { ... }
         }
       }
       ```
    3. 返回 `ActionResponse(action=Action.RESPONSE, response=message)`，由框架直接将 `message` 送入 TTS 下放音频播报给用户。
- [`main/xiaozhi-server/config.yaml`](../main/xiaozhi-server/config.yaml) 的默认 `functions` 列表包含留言和删除好友工具。

## 6. 测试与文档同步

- **`manager-api` 单元测试**：
  - `NicknamePhoneticMatcherTest`：覆盖精确匹配、同音异字（“小蓝/小兰”）、前后鼻音/平翘舌/边鼻音（“小陈/小程”、“小刘/小牛”）、初始昵称 vs 最新 `owner_title` 双重匹配、低相似度拒识。
  - `VoiceMsgServiceImplTest`：Mock 留言服务响应，覆盖加好友（含 `owner_title` 缺失回退尾号称呼、多好友播报合并、重试与幂等去重）、单人及多人同时发留言（一次拉取好友 -> 逐昵称模糊匹配 -> 汇总多好友名下多设备 `targets` -> 全部通过 / 部分好友未找到或被拒 / `NO_VALID_TARGETS` / 超过 50 台设备边界）、语音与智控台双入口解绑调用 `POST /v1/friendships/remove`。
- **`xiaozhi-server` 单元测试**：
  - `tests/plugins_func/test_send_voice_message.py` 与 `tests/core/handle/test_voice_msg_handler.py`：验证 WebSocket `voice_msg` 的 `add_friends` 加好友处理、`tts_broadcast` 接收留言设备预留 TTS 播报（含刚建连等待 TTS 就绪、写入 `dialogue` 上下文及回执）、`send_voice_message` 单人/多人参数解析、下发 `upload_auth` 帧及 `Action.RESPONSE` 返回。
- **补充设备联调协议说明**：见 [`docs/voice-msg-ws-protocol.md`](./voice-msg-ws-protocol.md)，包含设备端与 `xiaozhi-server` WebSocket 之间的 `voice_msg` JSON 报文约定（`add_friends`、`upload_auth`、`tts_broadcast`）。
