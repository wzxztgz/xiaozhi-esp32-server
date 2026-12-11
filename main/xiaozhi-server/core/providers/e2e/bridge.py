"""设备 Opus 与一家端到端上游之间的桥。

只有设备 hello 选择了男女声，且智能体配置了厂商时才会接通。
语音激活或引导还没结束时，音频继续走原来的 ASR。
"""

import asyncio

import numpy as np

from core.providers.e2e.barge import BargeGate
from core.providers.e2e.events import (
    AssistantTranscript,
    AudioDelta,
    BargeIn,
    ResponseFinished,
    ResponseStarted,
    ToolCall,
    UserTranscript,
)
from core.providers.e2e.factory import create_session
from core.providers.e2e.tencent import ensure_chinese_instructions
from core.utils.device_location import city_from_cell, resolve_device_city
from core.providers.e2e.tools import (
    credentials_ready,
    normalize_provider,
    normalize_voice,
    should_enter,
    spoken_tool_text,
    tool_output_text,
)
from core.utils.dialogue import Message
from core.utils.opus_encoder_utils import OpusEncoderUtils
from plugins_func.register import Action

_PCM_BUFFER_LIMIT = 16000 * 2 * 2  # 16 kHz、最多缓存 2 秒


def activation_in_progress(conn) -> bool:
    if getattr(conn, "voice_activation_handler", None) is not None:
        return True
    return bool(getattr(conn, "voice_onboarding", None))


class E2EBridge:
    # 工具超过这个时间还没返回，才先说「请稍等」。
    _TOOL_ACK_AFTER = 0.6

    def __init__(self, conn):
        self.conn = conn
        self.session = None
        self.starting = False
        self._lock = asyncio.Lock()
        self._pcm_buffer = bytearray()
        self._user_text = ""
        self._last_user_text = ""
        self._assistant_text = ""
        self._turn_open = False
        self._encoder = None
        self._reconnect_requested = False
        self._tool_ack_open = False
        self._tool_ack_gen = 0
        self._ack_spoiled = False
        self._pending_tool_reply = None
        self._drop_downlink = False
        self._barge = BargeGate()
        self._refresh_prompt_before_speech = True

    async def ensure_started(self, common_prompt=None):
        if self.conn.ete_active or getattr(self.conn, "ete_failed", False):
            return
        if activation_in_progress(self.conn):
            return
        async with self._lock:
            if self.conn.ete_active or self.starting or getattr(self.conn, "ete_failed", False):
                return
            if activation_in_progress(self.conn):
                return
            provider = normalize_provider((self.conn.config.get("e2e") or {}).get("provider"))
            voice = normalize_voice(getattr(self.conn, "ete_voice", None))
            if not should_enter(voice, provider):
                return
            if not credentials_ready(self.conn.config, provider):
                self.conn.logger.bind(tag=__name__).warning(
                    f"端到端厂商 {provider} 缺少凭证，这条连接继续走三段式"
                )
                self.conn.ete_failed = True
                return
            self.starting = True
        try:
            tools, _ = await asyncio.gather(self._wait_tools(), self._wait_location())
            if common_prompt is None:
                common_prompt = await self._read_common_prompt()
            city, source = resolve_device_city(self.conn)
            self.conn.logger.bind(tag=__name__).info(f"端到端定位: city={city}, source={source}")
            instructions = ensure_chinese_instructions(
                self.conn.prompt or self.conn.config.get("prompt") or "",
                location=city,
            )
            session = create_session(
                self.conn.config,
                provider,
                voice,
                instructions,
                tools,
                self._on_event,
            )
            if session is None:
                self.conn.ete_failed = True
                return
            session.common_prompt = common_prompt
            session.on_disconnect = self._on_upstream_lost
            self._upstream_lost = False
            await session.start()
            self.session = session
            self.conn.ete_active = True
            self.conn.logger.bind(tag=__name__).info(f"端到端会话已建立: {provider}/{voice}")
            buffered = bytes(self._pcm_buffer)
            self._pcm_buffer.clear()
            if buffered:
                self._refresh_prompt_before_speech = False
                await session.send_pcm(buffered)
        except Exception as exc:
            self.conn.ete_failed = True
            self.conn.ete_active = False
            self.conn.logger.bind(tag=__name__).error(f"端到端会话建立失败，退回三段式: {exc}")
            if self.session is not None:
                await self.session.close()
                self.session = None
        finally:
            self.starting = False

    async def feed_pcm(self, pcm: bytes):
        if not pcm:
            return
        if not self.conn.ete_active:
            self._pcm_buffer.extend(pcm)
            if len(self._pcm_buffer) > _PCM_BUFFER_LIMIT:
                del self._pcm_buffer[: len(self._pcm_buffer) - _PCM_BUFFER_LIMIT]
            return
        if self._playing():
            # 手动模式不打断。自动模式先把声音留下，说完一小段再切到聆听。
            if getattr(self.conn, "client_listen_mode", "auto") == "manual":
                return
            frames = self._barge.feed(pcm, aec=bool(getattr(self.conn, "client_aec", False)))
            if not frames or self.session is None:
                return
            self.conn._audio_rx_turn_logged = False
            self.conn.note_uplink_audio_start(source="e2e_barge")
            self.conn.logger.bind(tag=__name__).info(
                f"用户说完一个短句，停止播放并开始聆听: {len(frames)} 帧"
            )
            from core.handle.abortHandle import handleAbortMessage

            await handleAbortMessage(self.conn)
            await self._refresh_common_prompt()
            if self.session is None:
                return
            for frame in frames:
                await self.session.send_pcm(frame)
            return
        self.conn.note_uplink_audio_start(source="e2e")
        self._barge.reset_utterance()
        if self._refresh_prompt_before_speech and getattr(self.conn, "read_config_from_api", False):
            # 持续上行时跳过静音，尽可能在首个语音包送往上游之前读取。
            samples = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
            if samples.size and np.mean(samples ** 2) >= 300 ** 2:
                await self._refresh_common_prompt()
        if self.session is not None:
            await self.session.send_pcm(pcm)

    async def on_listen_start(self):
        self.conn._audio_rx_turn_logged = False
        if not self._playing():
            await self._refresh_common_prompt()
        self._refresh_prompt_before_speech = True
        if self.session is not None:
            await self.session.listen_start()

    async def on_listen_stop(self):
        if self.session is not None:
            await self.session.listen_stop()

    async def on_device_abort(self):
        """停掉正在播的这一轮，并重新打开麦克风。后面迟到的音频帧不再下发。"""
        self._drop_downlink = True
        self._turn_open = False
        self._refresh_prompt_before_speech = True
        self._barge.reset_utterance()
        self.conn.client_is_speaking = False
        if self._encoder is not None:
            self._encoder.reset_state()
        if self.session is not None:
            await self.session.set_playback(False)
            await self.session.cancel()
        generation = getattr(self, "_drop_gen", 0) + 1
        self._drop_gen = generation
        asyncio.create_task(self._release_drop(generation))

    def notify_tools_changed(self):
        if self.conn.ete_active and not self._reconnect_requested:
            self._reconnect_requested = True
            asyncio.create_task(self._reconnect())

    async def close(self):
        self.conn.ete_active = False
        if self.session is not None:
            await self.session.close()
            self.session = None

    async def _on_upstream_lost(self):
        """上游断开后解除静音，让下一句可以重新建立会话。"""
        if getattr(self, "_upstream_lost", False):
            return
        self._upstream_lost = True
        session = self.session
        self.session = None
        self.conn.ete_active = False
        self.conn.ete_failed = False
        if session is not None:
            session._muted = False
            session._closed = True
            session._followup_gen += 1
        if self._turn_open:
            await self._finish_turn()

    async def _reconnect(self, common_prompt=None):
        async with self._lock:
            self._reconnect_requested = False
            if not self.conn.ete_active:
                return
            old = self.session
            self.session = None
            self.conn.ete_active = False
            if old is not None:
                await old.close()
        self.conn.ete_failed = False
        await self.ensure_started(common_prompt)

    async def _read_common_prompt(self):
        if getattr(self.conn, "read_config_from_api", False):
            return await self.conn.read_common_prompt()
        return ""

    async def _refresh_common_prompt(self):
        if self.session is None or not getattr(self.conn, "read_config_from_api", False):
            return
        self._refresh_prompt_before_speech = False
        session = self.session
        prompt = await self._read_common_prompt()
        if session is not self.session or prompt == session.common_prompt:
            return
        if session.supports_instruction_update:
            await session.update_common_prompt(prompt)
        else:
            # 豆包只在创建上游会话时接收提示词，设备连接继续复用。
            await self._reconnect(prompt)

    async def _wait_location(self):
        """等提示词把城市定下来。基站城市已经在建连时拿到，不必等 IP。"""
        if getattr(self.conn, "prompt_manager", None) is None:
            return
        if getattr(self.conn, "location_ready", False) or city_from_cell(
            getattr(self.conn, "cell_location", None)
        ):
            return
        for _ in range(50):
            if getattr(self.conn, "location_ready", False):
                return
            await asyncio.sleep(0.1)

    async def _wait_tools(self):
        for _ in range(50):
            handler = getattr(self.conn, "func_handler", None)
            if handler is not None and getattr(handler, "finish_init", False):
                break
            await asyncio.sleep(0.1)
        if getattr(self.conn, "features", None) and self.conn.features.get("mcp"):
            client = getattr(self.conn, "mcp_client", None)
            if client is not None:
                for _ in range(30):
                    if await client.is_ready():
                        break
                    await asyncio.sleep(0.1)
        handler = getattr(self.conn, "func_handler", None)
        if handler is None:
            return []
        handler.tool_manager.refresh_tools()
        return handler.get_functions()

    async def _on_event(self, event):
        if isinstance(event, UserTranscript):
            await self._on_user_transcript(event)
        elif isinstance(event, AssistantTranscript):
            await self._on_assistant_transcript(event)
        elif isinstance(event, (ResponseStarted, AudioDelta)):
            await self._on_audio(event)
        elif isinstance(event, ResponseFinished):
            await self._finish_turn()
        elif isinstance(event, BargeIn):
            await self._on_barge_in()
        elif isinstance(event, ToolCall):
            await self._on_tool_call(event)

    async def _on_user_transcript(self, event: UserTranscript):
        if not event.final:
            self._user_text += event.text or ""
            # 最终识别出来之前，上游可能已经在说「解绑成功」。先把这句掐掉。
            await self._stop_upstream_if_skill_command(self._user_text)
            return
        text = event.text or self._user_text
        self._user_text = ""
        self._skill_hold = False
        self._last_user_text = text
        if not text:
            return
        if getattr(self.conn, "voice_msg_confirmation", None) is not None:
            from plugins_func.functions.send_voice_message import handle_friend_confirmation

            if await handle_friend_confirmation(self.conn, text, self._stop_upstream_reply):
                return
        from core.handle.sendAudioHandle import send_stt_message

        self.conn.dialogue.put(Message(role="user", content=text))
        await send_stt_message(self.conn, text, start_tts=False)
        if await self._take_skill_keyword(text):
            return

    async def _stop_upstream_if_skill_command(self, text) -> None:
        from core.handle.voice_activation import match_skill_command

        if getattr(self, "_skill_hold", False) or not match_skill_command(self.conn, text):
            return
        self._skill_hold = True
        await self._stop_upstream_reply()

    async def _stop_upstream_reply(self) -> None:
        if getattr(self.conn, "e2e_bridge", None) is None:
            self.conn.e2e_bridge = self
        from core.handle.abortHandle import handleAbortMessage

        await handleAbortMessage(self.conn)

    async def _take_skill_keyword(self, text) -> bool:
        """端到端没有本地意图识别。重新绑定、换昵称、换性格、补充性格、解绑和绑定技能仍走原来的关键字。"""
        from core.handle.voice_activation import dispatch_skill_keyword, match_skill_command

        command = match_skill_command(self.conn, text)
        if not command:
            return False
        # 上游已经听到这句话。先停掉设备和它正在说的内容，再把话筒交回本地引导。
        await self._stop_upstream_reply()
        await dispatch_skill_keyword(self.conn, command)
        return True

    async def _on_assistant_transcript(self, event: AssistantTranscript):
        if event.final:
            text = event.text or self._assistant_text
            self._assistant_text = ""
        else:
            self._assistant_text += event.text
            return
        if not text:
            return
        from core.handle.sendAudioHandle import send_tts_message

        # 转写只做字幕。声音来自上游的音频帧，不再把文本交回模型或本地 TTS 去念。
        self.conn.dialogue.put(Message(role="assistant", content=text))
        await send_tts_message(self.conn, "sentence_start", text)

    async def _on_audio(self, event):
        # 重新绑定或解绑交给本地引导时，上游迟到的声音不能再播出来。
        if self._drop_downlink or activation_in_progress(self.conn):
            # 被打断的那轮后面还会掉几帧。本地引导没结束前，新一轮也不要开麦。
            if activation_in_progress(self.conn) or not isinstance(event, ResponseStarted):
                return
            self._drop_downlink = False
        self.conn.client_abort = False
        if not self._turn_open:
            self._turn_open = True
            self._barge.begin_playback()
            self.conn.client_is_speaking = True
            # 播放时先不把麦交给上游。说完一小段再把缓冲送回去，避免一有声音就切断。
            if self.session is not None:
                await self.session.set_playback(True)
            from core.handle.sendAudioHandle import send_tts_message

            await send_tts_message(self.conn, "start")
        if not isinstance(event, AudioDelta) or not event.pcm:
            return
        self._barge.note_playback(_resample_pcm16(event.pcm, 24000, 16000))
        pcm = _resample_pcm16(event.pcm, 24000, 24000)
        encoder = self._encoder_for(24000)
        frames = []
        encoder.encode_pcm_to_opus_stream(pcm, False, frames.append)
        if not frames:
            return
        from core.handle.sendAudioHandle import sendAudio

        for frame in frames:
            await sendAudio(self.conn, frame)
        self._arm_stall_watchdog()

    def _arm_stall_watchdog(self):
        if not self._turn_open or self.session is None:
            return
        self._stall_gen = getattr(self, "_stall_gen", 0) + 1
        generation = self._stall_gen
        asyncio.create_task(self._finish_if_stalled(generation))

    async def _finish_if_stalled(self, generation: int):
        await asyncio.sleep(4)
        if generation != getattr(self, "_stall_gen", 0) or not self._turn_open or self.session is None:
            return
        waiting_for_tool = self._tool_ack_open or self._pending_tool_reply is not None
        await self._finish_turn()
        if waiting_for_tool or not self.conn.ete_active or self.session is None:
            return
        asyncio.create_task(self._reconnect())

    async def _finish_turn(self):
        self._stall_gen = getattr(self, "_stall_gen", 0) + 1
        self._refresh_prompt_before_speech = True
        if self._drop_downlink:
            # 丢掉标记留到下一轮 response.created 或超时，避免结束事件之后的残帧又播出来。
            self._turn_open = False
            self._pending_tool_reply = None
            self._tool_ack_open = False
            self._tool_ack_gen += 1
            self.conn.client_is_speaking = False
            if self.session is not None:
                await self.session.set_playback(False)
            return
        if self._assistant_text:
            await self._on_assistant_transcript(AssistantTranscript(self._assistant_text, True))
        if not self._turn_open:
            if self._tool_ack_open:
                self._release_tool_ack()
            return
        self._turn_open = False
        # 本轮播完后重新武装上行首包日志，便于下一轮对齐
        self.conn._audio_rx_turn_logged = False
        if self._encoder is not None:
            tail = []
            self._encoder.encode_pcm_to_opus_stream(b"", True, tail.append)
            if tail:
                from core.handle.sendAudioHandle import sendAudio

                for frame in tail:
                    await sendAudio(self.conn, frame)
            self._encoder.reset_state()
        if self.session is not None:
            await self.session.set_playback(False)
        from core.handle.sendAudioHandle import send_tts_message

        await send_tts_message(self.conn, "stop", None)
        session = self.session
        if self._tool_ack_open:
            self._release_tool_ack()
        elif session is not None and getattr(session, "_forcing", False):
            session._forcing = False
            # response.create 之后的下一轮会没有音频并拖到超时，这轮说完就换一条新会话。
            asyncio.create_task(self._reconnect())
        if self.conn.close_after_chat:
            asyncio.create_task(self.conn.close())

    async def _on_barge_in(self):
        # 上游一听到声音就会发这个事件。播放中改由本地留一段再判断，这里不立刻停。
        return

    def _is_mcp_tool(self, name: str) -> bool:
        for attr in ("mcp_client", "mcp_endpoint_client"):
            client = getattr(self.conn, attr, None)
            has_tool = getattr(client, "has_tool", None)
            if not callable(has_tool):
                continue
            try:
                if has_tool(name):
                    return True
            except Exception:
                continue
        executor = getattr(getattr(self.conn, "func_handler", None), "server_mcp_executor", None)
        manager = getattr(executor, "mcp_manager", None)
        is_mcp = getattr(manager, "is_mcp_tool", None)
        if not callable(is_mcp):
            return False
        try:
            return bool(is_mcp(name))
        except Exception:
            return False

    async def _release_drop(self, generation: int):
        await asyncio.sleep(1.5)
        if generation != getattr(self, "_drop_gen", 0) or not self._drop_downlink:
            return
        if activation_in_progress(self.conn):
            # 重新绑定或解绑还在本地引导里，继续丢掉上游迟到的声音。
            asyncio.create_task(self._release_drop(generation))
            return
        self._drop_downlink = False

    def _release_tool_ack(self):
        self._tool_ack_open = False
        if self.session is not None:
            self.session._forcing = False
        asyncio.create_task(self._speak_pending_tool())

    async def _ack_if_slow(self, generation: int):
        await asyncio.sleep(self._TOOL_ACK_AFTER)
        if generation != self._tool_ack_gen or self.session is None or self._pending_tool_reply is not None:
            return
        self._tool_ack_open = True
        # 这句是带文字的 response.create，会把原来的工具轮结束掉。
        # audio-s 之后不会因为空的 response.create 再开口。
        self._ack_spoiled = True
        await self.session.speak_now("请稍等，我查一下。")

    async def _on_tool_call(self, event: ToolCall):
        ack = self.session is not None and self.session.wants_response_followup()
        if ack:
            generation = self._tool_ack_gen
            asyncio.create_task(self._ack_if_slow(generation))
        handler = getattr(self.conn, "func_handler", None)
        if handler is None:
            text = "工具还没有准备好"
            result = None
        else:
            result = await handler.handle_llm_function_call(
                self.conn,
                {"name": event.name, "arguments": event.arguments, "id": event.call_id},
            )
            text = tool_output_text(result)
        self._tool_ack_gen += 1
        if self.session is None:
            return
        if getattr(self, "_ack_spoiled", False):
            self._pending_tool_reply = (event.call_id, text, result)
            await self._speak_pending_tool()
            return
        if not ack or not self._tool_ack_open:
            await self.session.submit_tool_result(event.call_id, text)
            if result is not None and result.action == Action.RECORD:
                await self.session.cancel()
            return
        self._pending_tool_reply = (event.call_id, text, result)
        await self._speak_pending_tool()

    async def _speak_pending_tool(self):
        if self._tool_ack_open or self._turn_open or self._pending_tool_reply is None:
            return
        if self.session is None:
            return
        _call_id, text, result = self._pending_tool_reply
        self._pending_tool_reply = None
        self._ack_spoiled = False
        if result is not None and result.action == Action.RECORD:
            await self.session.cancel()
            return
        spoken = spoken_tool_text(text)
        set_playback = getattr(self.session, "set_playback", None)
        if set_playback is not None:
            await set_playback(True)
        await self.session.speak_now(spoken, limit=400)
        generation = self._tool_ack_gen
        asyncio.create_task(self._unmute_if_unanswered(generation))

    async def _unmute_if_unanswered(self, generation: int):
        await asyncio.sleep(4)
        if generation != self._tool_ack_gen or self._turn_open or self.session is None:
            return
        await self.session.set_playback(False)

    def _playing(self) -> bool:
        return self._turn_open or bool(getattr(self.conn, "client_is_speaking", False))

    def _encoder_for(self, sample_rate: int) -> OpusEncoderUtils:
        if self._encoder is None or self._encoder.sample_rate != sample_rate:
            self._encoder = OpusEncoderUtils(sample_rate, 1, 60)
        return self._encoder


def _resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    if not pcm or src_rate == dst_rate:
        return pcm
    samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32)
    dst_len = int(len(samples) * dst_rate / src_rate)
    if dst_len <= 0:
        return b""
    src_x = np.linspace(0, 1, num=len(samples), endpoint=False)
    dst_x = np.linspace(0, 1, num=dst_len, endpoint=False)
    converted = np.interp(dst_x, src_x, samples)
    return np.clip(converted, -32768, 32767).astype(np.int16).tobytes()
