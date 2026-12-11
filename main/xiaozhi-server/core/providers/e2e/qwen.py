"""千问 Qwen3.8-Omni-Flash-Realtime 会话。

下行同时认 response.audio.delta 和 response.output_audio.delta。
不启用千问自带的联网搜索，工具结果按 function_call_output 回注。
"""

from core.providers.e2e.session import JsonRealtimeSession
from core.providers.e2e.tencent import ensure_chinese_instructions


class QwenSession(JsonRealtimeSession):
    provider = "qwen"

    def __init__(self, config, voice, instructions, tools, on_event):
        url = config.get("url") or "wss://cn-beijing.maas.qianwenaiapi.com/api-ws/v1/realtime"
        model = str(config.get("model") or "qwen3.8-omni-flash-realtime")
        if "model=" not in url:
            joiner = "&" if "?" in url else "?"
            url = f"{url}{joiner}model={model}"
        headers = {"Authorization": f"Bearer {config.get('api_key') or ''}"}
        super().__init__(
            url, headers, ensure_chinese_instructions(instructions),
            on_event, int(config.get("vad_silence_ms") or 300),
        )
        self.voice = voice
        self.model = model
        self.tools = tools

    def start_messages(self) -> list:
        session = {
            "model": self.model,
            "modalities": ["audio"],
            "voice": self.voice,
            "instructions": self.instruction_text(),
            "input_audio_format": "pcm",
            "output_audio_format": "pcm",
            "turn_detection": {
                "type": "server_vad",
                "silence_duration_ms": self.silence_ms,
            },
        }
        if self.tools:
            session["tools"] = self.tools
        return [{"type": "session.update", "session": session}]

    def wants_response_followup(self) -> bool:
        return True
