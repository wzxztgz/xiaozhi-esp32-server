本文档是开发类文档，如需部署小智服务端，[点击这里查看部署教程](../../README.md#%E9%83%A8%E7%BD%B2%E6%96%87%E6%A1%A3)

# 项目介绍

manager-api 该项目基于SpringBoot框架开发。

开发使用代码编辑器，导入项目时，选择`manager-api`文件夹作为项目目录

# 开发环境
JDK 21
Maven 3.8+
MySQL 8.0+
Redis 5.0+
Vue 3.x

# 接口文档
启动后打开：http://localhost:8002/xiaozhi/doc.html

## 语聊呼叫

设备与语音服务的联调流程见[语聊呼叫设备对接 API](../../docs/voice-call-manager-device.md)。

在智控台的参数管理中配置 `voice_call.base_url`（语聊服务根地址，支持 HTTP 和 HTTPS）、`voice_call.token`（后台 Bearer 凭据）和 `voice_call.timeout_ms`（默认 5000 毫秒），再开启 `voice_call.enabled`。好友查询沿用 `voice_message.*` 配置。语聊服务的协议见[语聊服务后台接口](../../docs/voice-call-backend-api.md)。

启用意图识别的角色会自动下发呼叫工具。部署更新后的 manager-api 和 xiaozhi-server 后，让设备重新连接以加载工具配置。

语音服务使用内部服务凭据调用 `POST /device/voice-call/calls/prepare`。请求格式沿用留言的 `senderMac` 和 `nicknames`，另加由调用方为本次呼叫生成的 `requestId`。

```json
{
  "requestId": "call-001",
  "senderMac": "02:00:00:00:00:01",
  "nicknames": ["小蓝", "土豆"]
}
```

业务结果位于 `Result.data`。收到 `CONFIRM_REQUIRED` 时，按[留言好友确认流程](../../docs/voice-msg-manager-device.md)发送 `confirmedSenderAccountId` 和 `selectedAccounts`，沿用原 `requestId`。manager-api 在单次申请中重试语聊服务时沿用同一编号和请求体。重新拨号时生成新编号。

收到 `OK` 时，业务数据包含 `call_id` 和 `expires_at`，可交给主叫设备。语聊服务通过 MQTT 向设备下发媒体授权。
