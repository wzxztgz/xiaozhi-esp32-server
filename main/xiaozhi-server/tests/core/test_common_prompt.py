import asyncio
from queue import Queue
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import core.connection as connection
from core.providers.e2e.bridge import E2EBridge
from core.providers.e2e.doubao import DoubaoSession
from core.providers.e2e.qwen import QwenSession
from core.providers.e2e.tencent import TencentSession
from core.utils.dialogue import Dialogue


def test_shared_prompt_changes_on_the_same_connection(monkeypatch):
    template = "你叫「{{assistant_name}}」。\n<规则>原文 {{other}}</规则>"
    settings = AsyncMock(side_effect=[
        "旧版接口",
        {"prompt": template, "assistantName": "小云"},
        {"prompt": template, "assistantName": "小雨"},
        OSError(),
        {"prompt": "", "assistantName": None},
    ])
    monkeypatch.setattr(connection, "get_common_prompt", settings)
    monkeypatch.setattr(connection, "log_perf", Mock())

    async def scenario():
        conn = connection.ConnectionHandler.__new__(connection.ConnectionHandler)
        conn.loop = asyncio.get_running_loop()
        conn.read_config_from_api = True
        conn.device_id = "00:11:22:33:44:55"
        conn._common_prompt = ""
        conn.dialogue = Dialogue()
        conn.dialogue.update_system_message("角色提示词")
        conn.tts = SimpleNamespace(tts_text_queue=Queue())
        conn.llm = SimpleNamespace(response=Mock(return_value=[]))
        conn.logger = Mock()
        conn.intent_type = "nointent"
        conn.memory = None
        conn.current_speaker = None
        conn.config = {}
        conn.session_id = "same-device-session"

        first = "你叫「小云」。\n<规则>原文 {{other}}</规则>"
        renamed = "你叫「小雨」。\n<规则>原文 {{other}}</规则>"
        for expected in ("旧版接口", first, renamed, renamed, ""):
            assert await asyncio.to_thread(conn.chat, "你好")
            session_id, history = conn.llm.response.call_args.args
            assert session_id == "same-device-session"
            assert history[0] == {
                "role": "system",
                "content": f"角色提示词\n\n{expected}" if expected else "角色提示词",
            }
            assert conn.dialogue.get_llm_dialogue()[0]["content"] == "角色提示词"

        assert settings.await_count == 5
        assert all(call.args == (conn.device_id,) for call in settings.await_args_list)

    asyncio.run(scenario())


def test_realtime_updates_instructions_before_audio(monkeypatch):
    async def scenario():
        for session_class in (QwenSession, TencentSession):
            read_prompt = AsyncMock(side_effect=["新的规则", ""])
            conn = SimpleNamespace(
                read_config_from_api=True,
                read_common_prompt=read_prompt,
                ete_active=True,
                note_uplink_audio_start=Mock(),
            )
            bridge = E2EBridge(conn)
            session = session_class({"url": "ws://test.invalid"}, "voice", "旧人设", [], None)
            session.common_prompt = "过期规则"
            events = []
            monkeypatch.setattr(session, "_send_json", AsyncMock(side_effect=events.append))
            bridge.session = session
            voice_frame = b"\x00\x10" * 320
            await bridge.feed_pcm(voice_frame)
            await bridge.feed_pcm(voice_frame)
            assert [event["type"] for event in events] == [
                "session.update", "input_audio_buffer.append", "input_audio_buffer.append",
            ]
            assert events[0]["session"]["instructions"].endswith("\n\n新的规则")
            await bridge.on_listen_start()
            assert "新的规则" not in events[-1]["session"]["instructions"]
            assert bridge.session is session
            assert read_prompt.await_count == 2

    asyncio.run(scenario())


def test_realtime_doubao_reopens_only_the_upstream_session(monkeypatch):
    async def scenario():
        prompt = "通用提示词" * 160
        conn = SimpleNamespace(
            read_config_from_api=True,
            read_common_prompt=AsyncMock(return_value=prompt),
            ete_active=True,
            note_uplink_audio_start=Mock(),
        )
        bridge = E2EBridge(conn)
        old_session = DoubaoSession({}, "voice", "角色提示词", [], None)
        monkeypatch.setattr(old_session, "close", AsyncMock())
        bridge.session = old_session
        new_session = DoubaoSession({}, "voice", "角色提示词", [], None)
        monkeypatch.setattr(new_session, "send_pcm", AsyncMock())

        async def start_new_session(common_prompt):
            assert not conn.ete_active
            new_session.common_prompt = common_prompt
            bridge.session = new_session
            conn.ete_active = True

        monkeypatch.setattr(bridge, "ensure_started", start_new_session)
        voice_frame = b"\x00\x10" * 320
        await bridge.feed_pcm(voice_frame)
        old_session.close.assert_awaited_once()
        assert conn.ete_active
        assert bridge.session is new_session
        assert new_session.start_messages()[0]["session"]["instructions"].endswith(prompt)
        new_session.send_pcm.assert_awaited_once_with(voice_frame)

    asyncio.run(scenario())
