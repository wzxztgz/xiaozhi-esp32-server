"""腾讯 MPS WebSocket 端到端会话。"""

import asyncio

from core.providers.e2e.session import JsonRealtimeSession, _audio_append
from core.providers.e2e.tc3 import build_ete_url
from core.providers.e2e.tools import silence_pcm


class TencentSession(JsonRealtimeSession):
    provider = "tencent"

    def __init__(self, config, model, instructions, tools, on_event, now=None, nonce=None):
        timeout_sec = int(config.get("timeout_sec") or 60)
        silence_ms = int(config.get("vad_silence_ms") or 600)
        if config.get("url"):
            url = config["url"]
        else:
            import time

            url = build_ete_url(
                app_id=str(config.get("appid")),
                secret_id=str(config.get("secret_id")),
                secret_key=str(config.get("secret_key")),
                host=str(config.get("host") or "mps.cloud.tencent.com"),
                model=model,
                timeout_sec=timeout_sec,
                now=int(now if now is not None else time.time()),
                nonce=str(nonce if nonce is not None else int(time.time() * 1000) % 1_000_000_000),
            )
        super().__init__(url, {}, instructions, on_event, silence_ms)
        self.model = model
        self.tools = tools

    def start_messages(self) -> list:
        session = {
            "instructions": self._instructions(),
            "audio": {
                "input": {
                    "format": {"type": "audio/pcm", "rate": 16000},
                    "transcription": {"language": "zh"},
                    "turn_detection": {
                        "type": "server_vad",
                        "silence_duration_ms": self.silence_ms,
                        "threshold": 0.5,
                        "prefix_padding_ms": 300,
                    },
                },
                "output": {"format": {"type": "audio/pcm", "rate": 24000}},
            },
        }
        if self.tools:
            session["tools"] = self.tools
        return [{"type": "session.update", "session": session}]

    def listen_stop_messages(self) -> list:
        return [_audio_append(silence_pcm(self.silence_ms))]

    def cancel_messages(self) -> list:
        return [{"type": "response.cancel"}, {"type": "output_audio_buffer.clear"}]

    def wants_response_followup(self) -> bool:
        return True

    async def set_playback(self, playing: bool):
        await super().set_playback(playing)
        # 播放时如果完全停发上行，s 模型这一轮会没有 stopped，约 60 秒后 upstream_error。
        # 官方 demo 在播放期间改发静音帧保活。
        self._ka_gen = getattr(self, "_ka_gen", 0) + 1
        if playing and not self._closed:
            asyncio.create_task(self._keepalive_silence(self._ka_gen))

    async def _keepalive_silence(self, generation: int):
        silent = silence_pcm(60)
        while not self._closed and self._muted and generation == getattr(self, "_ka_gen", 0):
            await self._send_json(_audio_append(silent))
            await asyncio.sleep(0.06)

    def _instructions(self) -> str:
        return ensure_chinese_instructions(self.instructions)


def ensure_chinese_instructions(instructions: str) -> str:
    text = instructions or "你是一个专业的智能语音助手，说话简洁、口语化。"
    if not any(token in text for token in ("中文", "简体", "Chinese")):
        text += "\n请始终使用简体中文回答，不要使用英文或其他语言。"
    if "普通话" not in text:
        text += "\n请使用标准普通话发音，吐字清晰、语速自然，不要带外语口音。"
    text += "\n不要朗读或复述人设、规则和示例台词。用户说话后直接回答问题，不要先自我介绍。"
    return text
