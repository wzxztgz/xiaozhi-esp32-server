"""豆包实时语音模型 3.0（Seeduplex 全双工）WebSocket JSON 会话。

接入文档：https://docs.volcengine.com/docs/doubao-voice/end-to-end-real-time-voice-full-duplex-version?lang=zh
模型依赖上行音频流保活，停麦必须发静音事件 input_audio_mute.commit，
恢复麦克风时发 input_audio_unmute.commit。不开启内置联网搜索。
"""

from core.providers.e2e.session import JsonRealtimeSession
from core.providers.e2e.tencent import ensure_chinese_instructions


class DoubaoSession(JsonRealtimeSession):
    provider = "doubao"
    paces_audio = True
    supports_instruction_update = False

    def __init__(self, config, voice, instructions, tools, on_event):
        url = (
            config.get("url")
            or "wss://openspeech.bytedance.com/api/v3/duplex/realtime/dialogue"
        )
        headers = {"X-Api-Key": str(config.get("api_key") or "")}
        super().__init__(
            url, headers, ensure_chinese_instructions(instructions),
            on_event, int(config.get("vad_silence_ms") or 300),
        )
        self.voice = voice
        self.model = str(config.get("model") or "1.2.6.1")
        self.tools = tools

    def start_messages(self) -> list:
        session = {
            "model": self.model,
            "instructions": self.instruction_text(),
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

    async def speak_now(self, text: str, limit: int = 120):
        """使用 Seeduplex 的 speech_text_buffer.commit 直接合成播报指定文本。"""
        spoken = " ".join((text or "").split())
        if not spoken or self._closed:
            return
        if len(spoken) > limit:
            spoken = spoken[:limit]
        self._followup_gen += 1
        self._awaiting_audio = False
        await self._send_json({"type": "speech_text_buffer.commit", "text": spoken})

    async def close(self):
        if not self._closed and self._ws is not None:
            try:
                await self._send_json({"type": "session.close"})
            except Exception:
                pass
        await super().close()
