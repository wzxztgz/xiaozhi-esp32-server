"""三家上游 WebSocket 的公共收发。"""

import asyncio
import base64
import json
import logging

import websockets

from core.providers.e2e.events import AudioDelta, ResponseStarted, parse_upstream

logger = logging.getLogger(__name__)


class JsonRealtimeSession:
    """一条 JSON 文本帧的实时会话。子类只负责组包。"""

    provider = ""
    paces_audio = False

    def __init__(self, url, headers, instructions, on_event, silence_ms=600):
        self.url = url
        self.headers = headers or {}
        self.instructions = instructions or ""
        self.on_event = on_event
        self.silence_ms = silence_ms
        self._ws = None
        self._reader = None
        self._pacer = None
        self._send_lock = asyncio.Lock()
        self._closed = False
        self._pcm_queue = asyncio.Queue()
        self._muted = False
        self._followup_gen = 0
        self._awaiting_audio = False

    def start_messages(self) -> list:
        return []

    def audio_messages(self, pcm: bytes) -> list:
        return [_audio_append(pcm)]

    def listen_stop_messages(self) -> list:
        from core.providers.e2e.tools import silence_pcm

        return [_audio_append(silence_pcm(self.silence_ms))]

    def listen_start_messages(self) -> list:
        return []

    def cancel_messages(self) -> list:
        return [{"type": "response.cancel"}]

    def tool_result_messages(self, call_id: str, text: str) -> list:
        return [
            {
                "type": "conversation.item.create",
                "item": {
                    "type": "function_call_output",
                    "call_id": call_id,
                    "output": text,
                },
            }
        ]

    def wants_response_followup(self) -> bool:
        return False

    async def start(self):
        self._ws = await websockets.connect(
            self.url,
            additional_headers=self.headers,
            max_size=8 * 1024 * 1024,
            open_timeout=10,
        )
        for message in self.start_messages():
            await self._send_json(message)
        self._reader = asyncio.create_task(self._read_loop())
        if self.paces_audio:
            self._pacer = asyncio.create_task(self._pace_audio())

    async def send_pcm(self, pcm: bytes):
        if not pcm or self._closed or self._muted:
            return
        if self.paces_audio:
            for chunk in _chunks(pcm, 640):
                self._pcm_queue.put_nowait(chunk)
            return
        for message in self.audio_messages(pcm):
            await self._send_json(message)

    async def listen_stop(self):
        for message in self.listen_stop_messages():
            await self._send_json(message)

    async def listen_start(self):
        self._muted = False
        for message in self.listen_start_messages():
            await self._send_json(message)

    async def set_playback(self, playing: bool):
        self._muted = playing
        if playing:
            self._drain_pcm()

    async def cancel(self):
        self._followup_gen += 1
        self._awaiting_audio = False
        for message in self.cancel_messages():
            await self._send_json(message)

    async def submit_tool_result(self, call_id: str, text: str):
        self._tool_reply = _spoken_tool_text(text)
        for message in self.tool_result_messages(call_id, text):
            await self._send_json(message)
        if self.wants_response_followup():
            self._awaiting_audio = True
            asyncio.create_task(self._followup_if_silent())

    async def close(self):
        self._closed = True
        self._followup_gen += 1
        for task in (self._reader, self._pacer):
            if task and not task.done():
                task.cancel()
        if self._ws is not None:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    async def _followup_if_silent(self):
        generation = self._followup_gen
        # 让出一次事件循环：音频如果已经在读，就不用再补一句。不再空等 1.2 秒。
        await asyncio.sleep(0)
        if generation != self._followup_gen or not self._awaiting_audio or self._closed:
            return
        self._awaiting_audio = False
        # s 模型会把 response.instructions 原样念出来，所以这里只能放要说的答案。
        instructions = getattr(self, "_tool_reply", "") or ""
        if not instructions:
            return
        self._forcing = True
        await self._send_json(
            {
                "type": "response.create",
                "response": {"instructions": instructions},
            }
        )

    async def speak_now(self, text: str):
        """马上把这句话交给模型念出来。不取消当前响应，避免丢掉还没回注的工具调用。"""
        spoken = " ".join((text or "").split())
        if not spoken or self._closed:
            return
        if len(spoken) > 120:
            spoken = spoken[:120]
        self._forcing = True
        self._followup_gen += 1
        self._awaiting_audio = False
        await self._send_json(
            {
                "type": "response.create",
                "response": {"instructions": spoken},
            }
        )

    async def force_speak(self, text: str):
        spoken = " ".join((text or "").split())
        if not spoken or self._closed or getattr(self, "_forcing", False):
            return
        if len(spoken) > 120:
            spoken = spoken[:120]
        self._forcing = True
        self._followup_gen += 1
        self._awaiting_audio = False
        await self._send_json({"type": "response.cancel"})
        await self._send_json(
            {
                "type": "response.create",
                "response": {"instructions": spoken},
            }
        )

    async def _pace_audio(self):
        while not self._closed:
            if self._muted:
                await asyncio.sleep(0.02)
                continue
            try:
                chunk = await asyncio.wait_for(self._pcm_queue.get(), timeout=0.02)
            except asyncio.TimeoutError:
                continue
            await self._send_json(_audio_append(chunk))
            await asyncio.sleep(0.02)

    async def _read_loop(self):
        try:
            async for raw in self._ws:
                if self._closed:
                    break
                if isinstance(raw, bytes):
                    continue
                try:
                    message = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                events = parse_upstream(message)
                if any(isinstance(event, (AudioDelta, ResponseStarted)) for event in events):
                    self._awaiting_audio = False
                    self._followup_gen += 1
                for event in events:
                    await self.on_event(event)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("端到端上游读取结束: %s", exc)
        finally:
            if not self._closed:
                self._closed = True
                callback = getattr(self, "on_disconnect", None)
                if callback is not None:
                    await callback()

    async def _send_json(self, message: dict):
        if self._closed or self._ws is None:
            return
        payload = json.dumps(message, ensure_ascii=False)
        async with self._send_lock:
            if self._ws is None or self._closed:
                return
            await self._ws.send(payload)

    def _drain_pcm(self):
        while not self._pcm_queue.empty():
            try:
                self._pcm_queue.get_nowait()
            except asyncio.QueueEmpty:
                break


def _spoken_tool_text(text: str) -> str:
    lines = [line.strip(" ·") for line in (text or "").splitlines() if line.strip()]
    spoken = "，".join(lines[:3])
    if len(spoken) > 120:
        spoken = spoken[:120]
    return spoken


def _audio_append(pcm: bytes) -> dict:
    return {
        "type": "input_audio_buffer.append",
        "audio": base64.b64encode(pcm).decode("ascii"),
    }


def _chunks(pcm: bytes, size: int):
    for offset in range(0, len(pcm), size):
        yield pcm[offset : offset + size]
