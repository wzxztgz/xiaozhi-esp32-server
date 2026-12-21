# ElevenLabs 音效部署说明

两端一起升级。适用于直接 MCP 调用，单个音效服务实例。smart_dispatch 未适配。

## 流程

语音 → 探索版输出英文音效描述 → Broker → 音效 MCP 请求 ElevenLabs 并暂存 MP3 → 返回 xatom_sfx_v3 和 audio_url → 探索版 GET 下载 → XAtom 播放。

随机音频地址有效 60 秒，到期清理。有效期内允许重复下载，不会重新生成或扣费。删除原 XATOM_SFX_URL 和 XATOM_SFX_TOKEN 配置。

## MCP 服务端 .env

项目 D:/mcd_mcp-master/mcd_mcp-master，保留已有配置。

~~~dotenv
ELEVENLABS_API_KEY=官方SoundEffects权限密钥
ELEVENLABS_GENERATION_TIMEOUT=60
XATOM_SFX_HOST=127.0.0.1
MCP_DOWNSTREAM_TOOL_TIMEOUT_MS=75000
~~~

配置密钥后自动启用。市场配置 elevenlabs-sfx-mcp.enabled=false 可以停用。端口 5018，MCP /mcp，音频 /audio/UUID.mp3。密钥只放生成服务器。

默认按 MCP 请求的协议和 Host 返回下载地址。Broker 使用私网地址连接且探索版能访问同一地址时，无需额外地址配置。

跨机裸进程需将 XATOM_SFX_HOST 改为私网监听地址。Docker 内已监听 0.0.0.0，在 compose 的 .env 设置 XATOM_SFX_PUBLISH_IP=宿主机私网IP，发布 5018。

反向代理或容器地址导致默认地址不可达时，仅在 MCP 服务端配置 XATOM_SFX_PUBLIC_BASE_URL=https://探索版可访问的音效服务域名。代理根路径 /mcp 和 /audio/ 必须指向同一实例。探索版无需配置 URL。

付费 /mcp 仅向可信 Broker 开放，公网需网关鉴权。代理不要接受任意 Host。临时地址持有者可在有效期下载，避免公开分享或完整记录地址。

## 分机 Broker .env

~~~dotenv
MCP_SERVERS_HOST=MCP服务器私网IP
XATOM_SFX_REMOTE=true
MCP_DOWNSTREAM_TOOL_TIMEOUT_MS=75000
~~~

同机无需 REMOTE。智能体工具白名单加入 elevenlabs-sfx-mcp，all 自动包含。权限以数据库为准。

## 探索版

项目 E:/xiaozhi-esp32-server-main/xiaozhi-esp32-server-latest，Python 目录 main/xiaozhi-server。不再配置下载 URL 和令牌。

可选超时参数（默认如下）放 Python 目录 .env 或 data/.env。进程环境优先于根 .env，根 .env 优先于 data/.env。

~~~dotenv
ELEVENLABS_GENERATION_TIMEOUT=60
ELEVENLABS_TRANSLATION_TIMEOUT=5
~~~

Docker 用 env_file 注入或挂载到 Python 实际目录。更新 requirements.txt（含 python-dotenv==1.2.2），保留 FFmpeg。现有参数管理 tool_call_timeout=80，刷新配置并重连设备。

中文在调用前经当前模型异步翻译，需当前模型有 api_key、base_url、model_name，支持 OpenAI 兼容接口。5 秒超时取消。英文直接调用，不做关键词匹配。

## 改动文件

MCP 新增 mcps/elevenlabs_sfx.js、tests/test_elevenlabs_sfx.mjs、docs/elevenlabs-sfx.md。
修改 mcp_broker.js、cluster/mcp_market.mjs、mcp_servers_starter.js、mcp_market.json、docker/mcp-servers.Dockerfile、deploy/compose.mcp-servers.yml、.env.example。

探索版相对 main/xiaozhi-server，新增 core/providers/tools/sound_effect.py、tests/core/check_sfx_playback.py。
修改三个 MCP executor、server_mcp/mcp_manager.py、requirements.txt。音效生成关闭通用自动重试。

## 部署验证

1. 同时更新两个项目，重启 MCP、Broker、探索版，设备重连。
2. GET http://MCP地址:5018/healthz，返回 ok 仅验证存活。
3. 工具列表应出现 generate_sound_effect。
4. 说“模拟三秒火车进站的声音”，生成完成后说“听听看。”并播放。
5. 核对返回 audio_url 在探索版服务器或容器可下载，60 秒后 404。
6. 测试复杂中文、打断和换题，旧音效不进入下一轮。
7. 官方 429 播报“现在生成音效的人有点多，稍后再试试吧。”

## 测试和限制

本地模拟联测验证 MCP 生成、临时音频下载、重复下载不生成、非法地址拒绝、并发、429、中文翻译取消、FFmpeg 解码与播放队列。真实生成、线上网络及真机喇叭仍待验证。

生成 1–10 秒，默认 5 秒。不支持循环、混音和每日额度。音频暂存内存，重启失效，多实例需共享存储或固定路由。已发出的生成请求取消后仍可能计费。

停用时将市场 enabled=false 并重启相关 MCP、Broker。真实 .env 不提交。
