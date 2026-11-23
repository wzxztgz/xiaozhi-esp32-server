# 设备端端到端语音对接

给固件用。这是探索模式，默认仍走原来的语音识别、大模型和语音合成。设备只在 `hello` 里声明要不要进入探索模式、用男声还是女声。当前连腾讯、豆包还是千问，在控制台该设备所属智能体的「端到端语音」里选。三家的密钥和男女声、模型映射在「模型配置 → 端到端语音模型」里填。

保存智能体后，按页面原有提示重启设备。`xiaozhi-server` 不用重启。智能体选「关闭」时，即使固件带了下面的字段，仍走三段式。

## 设备要做的事

连接地址仍是 OTA 返回的 `websocket.url`，请求头仍带 `device-id`。不要使用 WebRTC，也不要自己保存腾讯、豆包或千问的密钥。

不传 `features.ete` 时，消息和音频与现在完全一致。

探索模式在现有 `hello` 上多一个字段：

```json
{
  "type": "hello",
  "version": 1,
  "transport": "websocket",
  "features": {
    "mcp": true,
    "ete": "female"
  },
  "audio_params": {
    "format": "opus",
    "sample_rate": 16000,
    "channels": 1,
    "frame_duration": 60
  }
}
```

`features.ete` 只取 `female` 或 `male`。别的值等于没传。固件不传厂商名。

服务端回的 `hello.audio_params` 在探索模式下是 24 kHz、单声道、60 ms、Opus。设备按这个参数播放下行。

## 通话过程

消息类型不变：`hello`、`listen`、`abort`、`mcp`，音频仍是二进制 Opus。

| 方向 | 格式 |
| --- | --- |
| 上行 | 16 kHz、单声道、60 ms Opus |
| 下行 | 服务端 `hello` 声明的 24 kHz、单声道、60 ms Opus |

播放状态仍看 `tts` 的 `start`、`sentence_start`、`stop`。用户字幕看 `stt`。

推荐半双工：收到 `tts start` 后停麦，收到 `tts stop` 后再开麦。`listen stop` 可以直接停麦，尾静音由服务端补。豆包要求停麦期间发送静音事件，这一步也在服务端完成，固件不用区分三家。

播放过程中可以插话。服务端先把这段声音留下，音量要明显高于环境，并且不能只是扬声器漏回来的声音。等用户说完大约一个逗号那么短的一小段、出现自然停顿后，才停掉当前这轮并开始聆听，不会一有声音就切断。`hello.features.aec` 设为 true 表示设备已经做过回声消除，服务端会放宽音量要求。

打断仍发原来的 `abort`。

## MCP

`features.mcp` 为 true 时，仍在收到服务端 `hello` 之后应答 `initialize` 和 `tools/list`。工具由服务端调用，设备只执行自己上报的 MCP 工具。天气和联网搜索不在设备上执行。

固件还没改时，可以用浏览器页面代替设备：`main/ete-device-sim/index.html`。在该目录执行 `python3 -m http.server 8010`，打开 http://127.0.0.1:8010/ 。页面只发已有的 `hello`、`listen`、`abort` 和 Opus，音色用 `features.ete`。拾音打开后，播放期间麦克风继续上行。说完一个短句才会打断，按钮打断仍然立刻停。

## 断线和切换

| 情况 | 设备 |
| --- | --- |
| 智能体改了厂商或改回关闭 | 重启设备后生效 |
| 探索模式中途断开 | 重连时再发同样的 `hello` |
| 语音激活、昵称或技能引导还没完成 | 继续按原来的三段式说话，引导结束后的新连接才进入探索模式 |
