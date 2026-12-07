# 设备端与 xiaozhi-server WebSocket 留言协同报文说明

本文补充设备固件与 `xiaozhi-server` 现有 WebSocket 连接之间的 `type = "voice_msg"` JSON 文本帧约定，配合以下两份接口文档使用：

- 设备端 ↔ `xiaozhi-server` ↔ `manager-api` 完整对接规范：[voice-msg-manager-device.md](voice-msg-manager-device.md)
- 设备端对接留言业务服务 MQTT / HTTP：[voice-msg-device-api.md](voice-msg-device-api.md)
- 设备后台对接留言业务服务 HTTPS：[voice-msg-backend-api.md](voice-msg-backend-api.md)

## 1. 场景一：近场加好友

### 1.1 设备上报待添加好友的 MAC 列表（设备 -> `xiaozhi-server`）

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

### 1.2 服务端返回结果回执并下放 TTS 音频（`xiaozhi-server` -> 设备）

结构化回执文本帧：

```json
{
  "type": "voice_msg",
  "action": "add_friends_result",
  "session_id": "xxx",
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

当 `message` 需要播报且非幂等重复回执时，`xiaozhi-server` 同时通过当前 WebSocket 走标准 TTS 流程（`tts.start` -> `sentence_start` -> Opus 音频帧 -> `tts.stop`）下放语音播报。

## 2. 场景二：发送语音留言（Function Call 触发并下发上传授权）

用户在对话中说出“给小蓝发留言”或“给小蓝和土豆发留言”时，`xiaozhi-server` 通过内置 `send_voice_message` Function Call 调用 `manager-api` 完成好友列表查询、同音/近音昵称匹配、多设备汇总及 `POST /v1/message-batches` 申请。

遇到同名、同音异字等多个候选时，设备继续使用普通语音对话，用户按提示说出目标好友手机号后四位。多人留言会逐个确认有歧义的收件人。所有歧义收件人都已选定后，才创建批次并下发 `upload_auth`。语音删除好友也走普通对话和 TTS，用户说“删除好友小蓝”后按提示确认。固件沿用已有消息类型。详见 [设备与管理后台对接文档](./voice-msg-manager-device.md)。

至少一个接收目标通过检查时，`xiaozhi-server` 向发起设备下发 `upload_auth` JSON 文本帧，并同时通过 TTS 下放 `message` 语音提示：

```json
{
  "type": "voice_msg",
  "action": "upload_auth",
  "session_id": "xxx",
  "code": "OK",
  "message": "你可以发送这条留言了。",
  "data": {
    "batch_id": "batch_0123456789abcdef0123456789abcdef",
    "sender_account_id": "10",
    "sender_mac": "02:00:00:00:00:01",
    "state": "pending",
    "created_at": "2026-12-02T10:00:00+08:00",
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

设备端收到 `upload_auth` 后，按 [voice-msg-device-api.md 第 6 节](voice-msg-device-api.md) 录音并向 `data.upload.url` 发起单次 `PUT` 上传原始音频字节。

## 3. 场景三：接收留言设备的预留 TTS 播报接口

当接收设备通过留言业务服务 MQTT 收到 `message.available` 提醒（或上传完成后需要播报服务端提示）时，可通过 WebSocket 向 `xiaozhi-server` 发送 `tts_broadcast` 请求直接合成下发语音：

### 3.1 设备请求播报（设备 -> `xiaozhi-server`）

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
        "sender": {
          "account_id": "account-a",
          "sender_nickname": "小星"
        }
      }
    ]
  }
}
```

- `text`：必填，待直接合成播报的文本（不经过大模型改写）。
- `record_dialogue`：可选，默认 `true`。开启后会将该提示及 `data.messages` 中的非敏感标识（`message_id`、`sender_nickname`、`account_id`）写入当前会话历史，以便播报结束后用户口头回答“收听”时模型能准确关联对应留言并调用设备侧 MCP。

### 3.2 服务端回执（`xiaozhi-server` -> 设备）

```json
{
  "type": "voice_msg",
  "action": "tts_broadcast_result",
  "session_id": "xxx",
  "request_id": "tts-req-001",
  "code": "OK",
  "message": "已提交播报"
}
```
