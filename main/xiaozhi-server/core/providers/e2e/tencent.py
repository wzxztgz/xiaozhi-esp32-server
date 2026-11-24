"""腾讯 MPS WebSocket 端到端会话。"""

import asyncio

from core.providers.e2e.session import JsonRealtimeSession, _audio_append
from core.providers.e2e.tc3 import build_ete_url
from core.providers.e2e.tools import silence_pcm


class TencentSession(JsonRealtimeSession):
    provider = "tencent"

    def __init__(self, config, model, instructions, tools, on_event, now=None, nonce=None):
        timeout_sec = int(config.get("timeout_sec") or 60)
        silence_ms = int(config.get("vad_silence_ms") or 300)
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


_SPOKEN_PROMPT_LIMIT = 480
_SPEECH_SUFFIXES = (
    "\n请始终使用简体中文回答，不要使用英文或其他语言。",
    "\n请使用标准普通话发音，吐字清晰、语速自然，不要带外语口音。",
    "\n闲聊、常识和解释原因直接回答，不要调用工具。只有用户明确要听新闻时才调用新闻工具。只有用户询问天气时才调用天气。只有刚发生、你确实不知道的事才调用联网搜索。",
    "\n工具返回的是资料，先整理成口语再回答，不要朗读标题、字段和符号。",
    "\n不要朗读或复述人设、规则和示例台词。用户说话后直接回答问题，不要先自我介绍。",
)


_LOCATION_PREFIX = "\n用户当前大致在"


def location_clause(city: str) -> str:
    """加在截短之后，避免默认城市被 480 字的人设截掉。"""
    name = str(city or "").strip()
    if not name:
        return ""
    return (
        f"{_LOCATION_PREFIX}{name}，这是粗略定位，仅供参考。不要主动报位置。"
        f"用户问在哪里、本地，或没说城市时，用{name}。"
        f"问天气时调用天气工具，地点用{name}。"
    )


def _split_location_clause(text: str) -> tuple:
    index = text.rfind(_LOCATION_PREFIX)
    if index < 0:
        return text, ""
    return text[:index].rstrip(), text[index:]


def ensure_chinese_instructions(instructions: str, location: str = "") -> str:
    """端到端只带短口语人设。完整提示词仍留给三段式。

    location 在截短和固定后缀之后追加。再调用一次时保留这句，避免会话
    启动时第二次整理把城市裁掉。
    """
    body, existing_location = _split_location_clause(instructions or "")
    text = _strip_speech_suffixes(body)
    text = _shorten_spoken_prompt(text)
    if not any(token in text for token in ("中文", "简体", "Chinese")):
        text += _SPEECH_SUFFIXES[0]
    if "普通话" not in text:
        text += _SPEECH_SUFFIXES[1]
    if "才调用联网搜索" not in text:
        text += _SPEECH_SUFFIXES[2]
    if "不要朗读标题" not in text:
        text += _SPEECH_SUFFIXES[3]
    if not text.endswith(_SPEECH_SUFFIXES[4]):
        text += _SPEECH_SUFFIXES[4]
    clause = location_clause(location) if str(location or "").strip() else existing_location
    if clause:
        text += clause if clause.startswith("\n") else "\n" + clause
    return text


def _strip_speech_suffixes(text: str) -> str:
    changed = True
    while changed:
        changed = False
        for suffix in _SPEECH_SUFFIXES:
            if text.endswith(suffix):
                text = text[: -len(suffix)]
                changed = True
    return text.strip()


def _shorten_spoken_prompt(text: str) -> str:
    text = (text or "").strip()
    if not text:
        return "你是一个专业的智能语音助手，说话简洁、口语化。"
    if len(text) <= _SPOKEN_PROMPT_LIMIT:
        return text
    cut = text[:_SPOKEN_PROMPT_LIMIT]
    for sep in ("\n", "。", "；"):
        index = cut.rfind(sep)
        if index >= 160:
            return cut[: index + 1].strip()
    return cut.strip()
