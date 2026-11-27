### 时钟对齐（`clock.sync`）

`wall_time_ms` 来自 OTA 校时，未做往返延迟补偿，只能作粗参考，不能用于跨端耗时对齐。
需要把端侧事件和服务端时间线对齐时，使用 `clock.sync`：

- 每次音频通道打开后，设备通过 WebSocket 文本帧发送 4 个探针（间隔 150ms）：

  ```json
  {"type":"time_sync","id":7,"mono_us":123456789}
  ```

- 服务端原样回显 `id`、`mono_us`，并附上服务端 epoch 毫秒：

  ```json
  {"type":"time_sync","id":7,"mono_us":123456789,"server_ms":1795617738014}
  ```

- 设备取 **RTT 最小** 的样本作为锚点（NTP 经典做法，排队最少、误差最接近单向时延），
  输出 `clock.sync` 事件，随后本轮结束，不再产生额外流量。

| 字段 | 含义 |
|---|---|
| `rtt_ms` | 最优样本的往返时延 |
| `offset_ms` | `服务端 epoch 毫秒 - 设备单调时钟毫秒` |
| `anchor_mono_ms` | 锚点对应的设备单调时钟（毫秒） |
| `anchor_server_ms` | 锚点对应的服务端 epoch（毫秒） |
| `samples` / `sent` | 成功样本数 / 实际发送数 |

云端换算任意事件的服务端时间：

```text
server_ms(event) = event.uptime_ms + offset_ms
```

误差上界约为 `rtt_ms / 2`。示例：

```text
I (...) Telemetry: EVENT {"event_name":"clock.sync","result":"success","duration_ms":601,
  "attributes":{"source":"ws_probe","samples":"4","sent":"4","rtt_ms":"42","offset_ms":"-180",
  "anchor_mono_ms":"22610","anchor_server_ms":"1795617743255"}}
```

说明：

- 只有 WebSocket 链路支持探针；MQTT 链路上会跳过，不产生 `clock.sync`。
- 探针失败（`result=failure`，`reason` 为 `all_lost` / `send_failed`）表示本轮未对齐，
  云端应退化为只使用设备内相对时间。
- 锚点基于单调时钟，系统校时跳变不影响已记录的会话数据。

服务端本轮音频时间线（epoch 毫秒，可与 `offset_ms` 对齐）：

```text
开始收到设备端音频 server_ms=... source=asr|e2e|e2e_barge
开始下发设备端音频 server_ms=... bytes=...
```

- 上行：自动模式在 VAD 首次检出语音时记一次；手动模式在 listen 后首帧记一次；端到端在本轮首次转发 PCM 时记一次。
- 下行：每句第一个 Opus 帧真正写入 WebSocket 时记一次。

服务端内部响应链路还会输出统一的 `[PERF]` 日志：

```text
[PERF] event=asr_final server_ms=... monotonic_ms=... text_length=...
```

| 事件 | 含义 |
|---|---|
| `last_voice_received` | 服务端收到最后一帧人声 |
| `last_voice_sent_to_asr` | 最后一帧人声发给 ASR Provider |
| `asr_end_window_filled` | 配置的 ASR 尾静音窗口发送完成 |
| `asr_final` | ASR 返回最终识别文本 |
| `main_llm_request_start` | 主 LLM 请求开始 |
| `main_llm_first_output_ready` | 主 LLM 首个有效文本或工具调用已形成 |
| `tool_start` / `tool_end` | 业务工具实际执行区间 |
| `answer_llm_prepare` | 工具结果已准备交给回答 LLM |
| `answer_llm_start` | 工具结果整理 LLM 请求开始 |
| `answer_llm_first_output_ready` | 工具结果整理后的首个有效文本形成 |
| `first_tts_text_enqueue` | 首段可播报文本进入 TTS 队列 |
| `first_tts_text_dequeue` | TTS 工作线程取出首段文本 |
| `tts_provider_first_audio` | TTS Provider 返回首个音频包 |
| `first_opus_ready` | 首个 Opus 音频帧编码完成 |

- `server_ms` 是 epoch 毫秒，可与成功的 `clock.sync` 锚点直接对齐。
- `monotonic_ms` 只用于计算同一服务进程内的阶段耗时，避免系统校时跳变影响结果。
- 端到端完整响应仍以“开始收到设备端音频”和“开始下发设备端音频”两个现有边界日志为准，不重复打点。
