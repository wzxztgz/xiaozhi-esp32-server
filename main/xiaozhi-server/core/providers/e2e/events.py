"""上游事件归一。三家客户端都产出这些事件，桥不再关心厂商报文。"""

from dataclasses import dataclass


@dataclass
class UserTranscript:
    text: str
    final: bool


@dataclass
class AssistantTranscript:
    text: str
    final: bool


@dataclass
class AudioDelta:
    pcm: bytes


@dataclass
class ResponseStarted:
    pass


@dataclass
class ResponseFinished:
    cancelled: bool = False


@dataclass
class BargeIn:
    pass


@dataclass
class ToolCall:
    call_id: str
    name: str
    arguments: str


_AUDIO_DELTA = {
    "response.output_audio.delta",
    "response.audio.delta",
}
_ASSISTANT_DELTA = {
    "response.output_audio_transcript.delta",
    "response.audio_transcript.delta",
    "response.output_text.delta",
}
_ASSISTANT_DONE = {
    "response.output_audio_transcript.done",
    "response.audio_transcript.done",
    "response.output_text.done",
}


def parse_upstream(message: dict) -> list:
    """把腾讯、豆包、千问的下行 JSON 收成统一事件。认不出的类型返回空列表。"""
    if not isinstance(message, dict):
        return []
    event_type = message.get("type") or ""
    if event_type in _AUDIO_DELTA:
        pcm = _decode_audio(message.get("delta") or message.get("audio"))
        return [AudioDelta(pcm)] if pcm else []
    if event_type in _ASSISTANT_DELTA:
        text = message.get("delta") or message.get("text") or ""
        return [AssistantTranscript(str(text), False)] if text else []
    if event_type in _ASSISTANT_DONE:
        text = message.get("transcript") or message.get("text") or ""
        return [AssistantTranscript(str(text), True)] if text else []
    if event_type == "conversation.item.input_audio_transcription.delta":
        text = message.get("delta") or ""
        return [UserTranscript(str(text), False)] if text else []
    if event_type == "conversation.item.input_audio_transcription.completed":
        text = message.get("transcript") or ""
        return [UserTranscript(str(text), True)] if text else []
    if event_type in ("response.created", "response.output_audio.started"):
        return [ResponseStarted()]
    if event_type == "response.done":
        response = message.get("response") or {}
        cancelled = response.get("status") == "cancelled"
        return [ResponseFinished(cancelled)]
    if event_type in ("response.canceled", "response.cancelled"):
        return [ResponseFinished(True)]
    # s 模型经常不发 response.done，音频结束以这个事件为准。
    if event_type == "output_audio_buffer.stopped":
        return [ResponseFinished(False)]
    if event_type == "input_audio_buffer.speech_started":
        return [BargeIn()]
    if event_type == "response.function_call_arguments.done":
        return _parse_tool_calls(message)
    return []


def _parse_tool_calls(message: dict) -> list:
    items = message.get("items")
    if isinstance(items, list) and items:
        calls = []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            call_id = item.get("call_id") or item.get("id")
            if name and call_id:
                calls.append(
                    ToolCall(str(call_id), str(name), str(item.get("arguments") or ""))
                )
        return calls
    name = message.get("name")
    call_id = message.get("call_id") or message.get("id")
    if not name or not call_id:
        return []
    return [ToolCall(str(call_id), str(name), str(message.get("arguments") or ""))]


def _decode_audio(payload) -> bytes:
    if not payload or not isinstance(payload, str):
        return b""
    import base64

    try:
        return base64.b64decode(payload)
    except Exception:
        return b""
