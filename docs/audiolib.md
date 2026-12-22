# AudioLib 场景音乐接入与部署

## 功能和调用链

用户要求专注、放松、睡眠或运动音乐→探索版模型调用play_audiolib_music并选择library→Broker转发到AudioLib MCP→MCP携带平台Key请求https://api.audiolib.ai/v1/audio→返回音乐HTTPS地址与名称→探索版校验域名并送入当前会话→FFmpeg边下载边解码，按现有音频帧节奏下发到XAtom。

不等待整首下载，不落盘保存整首音乐。密钥仅放MCP服务；用户无单独OAuth。每次取曲可能消耗平台额度，失败不自动重试；播放中打断取消FFmpeg，已提交请求可能已经计费。

分类：audio.ambient/focus/relax/sleep/background/default/workout/energy/guofeng/electronic，由模型按语义选择，默认audio.ambient。本次只取一首，不支持指定歌名、自动接下一首、循环或断点恢复。再次取同类音乐不保证同一首。

## 环境配置（MCP服务端）

实际文件：MCP进程使用的mcpservers.env；参考deploy/env.mcp-servers.example。保留其它MCP服务原有配置。

```dotenv
# 必填；留空时启动器跳过AudioLib
AUDIOLIB_API_KEY=平台密钥
# 可选，只控制Docker宿主机端口发布；默认127.0.0.1
# 分机时填MCP服务器私网IP
# AUDIOLIB_PUBLISH_IP=10.0.0.21
```

没有AUDIOLIB_HOST或AUDIOLIB_REMOTE。服务内部固定0.0.0.0:5019，POST /mcp，GET /healthz。AUDIOLIB_PUBLISH_IP不是音乐下载地址。仅向可信Broker开放端口，裸进程使用主机防火墙限制访问。

探索版无新增环境变量，broker.env不变。沿用已有MCP_SERVERS_HOST、工具超时及其它服务配置，不把AudioLib Key复制到Broker或探索版。

## 部署步骤

1. 两端基于已合并的ElevenLabs版本：MCP master至少包含7b1673d，探索版main至少包含2e6e93c；更新本次两个PR。
2. 构建MCP镜像使用现有docker/mcp-servers.Dockerfile，依赖仍为现有Node包，无新增依赖。探索版保留现有Python依赖和FFmpeg。
3. MCP机在部署目录保留完整mcpservers.env。本次compose的env_file改为mcpservers.env；原来使用.env的MCP部署需把其已有内容迁入mcpservers.env，保留其它服务的Key和配置，勿覆盖成只有AudioLib一项。Broker机器的文件不迁移、不修改。
4. Docker启动示例：docker compose --env-file mcpservers.env -f compose.mcp-servers.yml up -d --force-recreate mcp-servers。--env-file供端口变量替换，服务env_file供容器内部读取，二者均指向同一文件。
5. 裸进程批量启动示例：node --env-file=mcpservers.env mcp_servers_starter.js；独立AudioLib可直接node mcps/audiolib.js，它会读取根目录mcpservers.env。若使用start_all.js，也需通过--env-file=mcpservers.env启动，保留原有其余配置。先停旧实例避免端口占用。
6. 更新探索版并重启。市场新增audiolib-mcp（enabled=true，5019/mcp）；智能体工具白名单加入audiolib-mcp，原all沿用。Broker按既有服务注册/补连机制加载；本次Broker代码只补AudioLib错误不重试分支，部署更新代码需重启Broker进程，broker.env无需调整。
7. 确认Broker能访问http://MCP私网地址:5019/mcp，探索版可直连AudioLib HTTPS媒体域名。音乐数据不经过5019；FFmpeg本次读取显式不使用HTTP代理。

## 超时、缓存与取消

MCP取曲请求上限15秒，探索版准备阶段最多60秒且受现有tool_call_timeout限制，FFmpeg网络读写等待上限10秒。读取停滞时仍有50ms取消检测。不会缓存完整音乐，进程重启或断线后不自动恢复。每个连接保留最近实际下发的音乐名称和类别；同轮打断代次变化和新会话会丢弃旧任务。没有新增用户额度、共享曲库或跨实例播放状态。

## 本地验证与待验收

- 模拟接口：工具发现、分类参数、允许域名、429、错误结果、入队、会话切换和同轮打断取消。
- 真实FFmpeg：增量输出60ms PCM帧、取消停滞读取、退出子进程；同时回归ElevenLabs循环和TTS顺序。
- 之前真实AudioLib单次MPV测试：API/MCP673ms，播放器缓冲3476ms，总起播4249ms，播放5秒。这是历史电脑单次结果，不是XAtom首声指标；本次不再次消耗取曲额度。
- 待验收：部署后的XAtom完整链路、语音打断停止时间、长曲流畅度、真实模型分类/工具选择，以及实际网络可达性。smart_dispatch尚未适配，本次为直接MCP路径。

部署验收话术：“放一点适合工作的音乐”“来点放松的音乐”，在播放中说“停止”。核对一次取曲、正文音频持续下发及停止后无旧轮音频。

## 回退

先停止播放，两端恢复前版本并重启。停用市场audiolib-mcp并重新加载工具列表。若回退MCP Compose，也恢复对应env_file文件路径；保留mcpservers.env和其它服务配置，不删除声音库、音乐文件或broker.env。
