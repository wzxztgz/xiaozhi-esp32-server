"""豆包实时音视频 WebSocket JSON 会话。

不用火山 RTC，也不用旧的二进制 dialogue 协议。半双工停麦必须发静音事件，
否则上游会因为收不到音频而超时。不开启内置联网搜索。
"""

from core.providers.e2e.session import JsonRealtimeSession
from core.providers.e2e.tencent import ensure_chinese_instructions


class DoubaoSession(JsonRealtimeSession):
    provider = "doubao"
    paces_audio = True

    def __init__(self, config, voice, instructions, tools, on_event):
        url = config.get("url") or "wss://openspeech.bytedance.com/api/v3/realtime"
        headers = {"X-Api-Key": str(config.get("api_key") or "")}
        super().__init__(url, headers, instructions, on_event, int(config.get("vad_silence_ms") or 300))
        self.voice = voice
        self.model = str(config.get("model") or "1.3.0.0")
        self.tools = tools

    def start_messages(self) -> list:
        session = {
            "model": self.model,
            "instructions": ensure_chinese_instructions(self.instructions),
            "audio": {
                "input": {"format": {"type": "pcm", "rate": 16000}},
                "output": {
                    "format": {"type": "pcm_s16le", "rate": 24000},
                    "voice": self.voice,
                },
            },
        }
        if self.tools:
            session["tools"] = self.tools
        return [{"type": "session.create", "session": session}]

    def listen_stop_messages(self) -> list:
        return [{"type": "input_audio_mute.commit"}]

    def listen_start_messages(self) -> list:
        return [{"type": "input_audio_unmute.commit"}]

    def tool_result_messages(self, call_id: str, text: str) -> list:
        return [
            {
                "type": "conversation.item.create",
                "items": [
                    {
                        "call_id": call_id,
                        "role": "tool",
                        "content": [{"type": "input_text", "text": text}],
                    }
                ],
            }
        ]

    async def set_playback(self, playing: bool):
        await super().set_playback(playing)
        if playing:
            await self._send_json({"type": "input_audio_mute.commit"})
        else:
            await self._send_json({"type": "input_audio_unmute.commit"})
