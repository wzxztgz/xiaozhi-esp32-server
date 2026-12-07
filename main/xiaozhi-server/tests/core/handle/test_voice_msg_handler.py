"""测试 WebSocket voice_msg 消息处理器（加好友 + 接收留言设备预留 TTS 播报接口）"""
import asyncio
import json
import queue
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from core.handle.textMessageHandlerRegistry import TextMessageHandlerRegistry
from core.providers.tts.dto.dto import SentenceType
from core.utils.dialogue import Dialogue


class _FakeTTS:
    def __init__(self):
        self.tts_text_queue = queue.Queue()
        self.stored = {}
        self.sentences = []

    def store_tts_text(self, sentence_id, text):
        self.stored[sentence_id] = text

    def tts_one_sentence(self, conn, content_type, content_detail=None):
        self.sentences.append((content_type, content_detail))


def _make_conn(tts=None):
    sent_frames = []

    async def fake_send(payload: str):
        sent_frames.append(json.loads(payload))

    logger = MagicMock()
    logger.bind.return_value = logger

    return SimpleNamespace(
        device_id="02:00:00:00:00:01",
        headers={"device-id": "02:00:00:00:00:01"},
        session_id="sess-voice-01",
        websocket=SimpleNamespace(send=fake_send),
        tts=tts,
        ete_active=False,
        e2e_bridge=None,
        dialogue=Dialogue(),
        client_abort=False,
        client_is_speaking=False,
        last_activity_time=0,
        sentence_id=None,
        logger=logger,
        sent_frames=sent_frames,
    )


@pytest.mark.asyncio
async def test_voice_msg_add_friends_dispatches_and_speaks_result():
    tts = _FakeTTS()
    conn = _make_conn(tts=tts)
    registry = TextMessageHandlerRegistry()
    handler = registry.get_handler("voice_msg")
    assert handler is not None

    api_resp = {
        "code": "OK",
        "message": "你已添加小蓝为好友。",
        "shouldBroadcast": True,
        "results": [{"peer_account_id": "20", "status": "ADDED"}],
    }

    with patch(
        "core.handle.textHandler.voiceMsgMessageHandler.post_manager_voice_msg_api",
        new=AsyncMock(return_value=api_resp),
    ), patch(
        "core.handle.voice_msg_helper.send_stt_message",
        new=AsyncMock(),
    ):
        await handler.handle(
            conn,
            {
                "type": "voice_msg",
                "action": "add_friends",
                "request_id": "f-req-1",
                "macs": ["02:00:00:00:00:02"],
            },
        )
        await asyncio.gather(*list(handler._background_tasks))

    assert any(
        f.get("type") == "voice_msg"
        and f.get("action") == "add_friends_result"
        and f.get("code") == "OK"
        for f in conn.sent_frames
    )
    assert len(tts.sentences) == 1
    assert tts.sentences[0][1] == "你已添加小蓝为好友。"
    queued_types = [tts.tts_text_queue.get().sentence_type for _ in range(2)]
    assert queued_types == [SentenceType.FIRST, SentenceType.LAST]


@pytest.mark.asyncio
async def test_voice_msg_tts_broadcast_waits_for_tts_init_and_records_dialogue_context():
    conn = _make_conn(tts=None)
    registry = TextMessageHandlerRegistry()
    handler = registry.get_handler("voice_msg")

    delayed_tts = _FakeTTS()
    sleep_calls = 0

    async def yielding_sleep(_delay):
        nonlocal sleep_calls
        sleep_calls += 1
        if sleep_calls >= 2 and conn.tts is None:
            conn.tts = delayed_tts
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        loop.call_soon(fut.set_result, None)
        await fut

    with patch("core.handle.voice_msg_helper.asyncio.sleep", new=yielding_sleep), patch(
        "core.handle.voice_msg_helper.send_stt_message", new=AsyncMock()
    ):
        await handler.handle(
            conn,
            {
                "type": "voice_msg",
                "action": "tts_broadcast",
                "request_id": "tts-001",
                "text": "你有来自小星的1条留言，是否收听？",
                "record_dialogue": True,
                "data": {
                    "messages": [
                        {
                            "message_id": "msg_b_001",
                            "sender": {
                                "account_id": "account-a",
                                "sender_nickname": "小星",
                            },
                        }
                    ]
                },
            },
        )
        await asyncio.gather(*list(handler._background_tasks))

    assert len(delayed_tts.sentences) == 1
    assert delayed_tts.sentences[0][1] == "你有来自小星的1条留言，是否收听？"
    assert any(
        f.get("action") == "tts_broadcast_result" and f.get("code") == "OK"
        for f in conn.sent_frames
    )

    # 验证对话历史已记录待收听留言上下文，方便后续用户说“收听”时衔接设备端 MCP
    assert len(conn.dialogue.dialogue) == 1
    recorded = conn.dialogue.dialogue[0].content
    assert "你有来自小星的1条留言，是否收听？" in recorded
    assert "msg_b_001" in recorded
    assert "小星" in recorded


@pytest.mark.asyncio
async def test_voice_msg_e2e_mode_and_idempotent_replay_suppresses_duplicate_broadcast():
    spoken = []

    async def fake_speak_now(text):
        spoken.append(text)

    conn = _make_conn(tts=None)
    conn.ete_active = True
    conn.e2e_bridge = SimpleNamespace(session=SimpleNamespace(speak_now=fake_speak_now))

    registry = TextMessageHandlerRegistry()
    handler = registry.get_handler("voice_msg")

    # 1. 幂等重放时不重复播报 TTS
    replay_resp = {
        "code": "OK",
        "message": "你已添加小蓝为好友。",
        "shouldBroadcast": False,
        "results": [{"peer_account_id": "20", "status": "ALREADY_FRIENDS"}],
    }
    with patch(
        "core.handle.textHandler.voiceMsgMessageHandler.post_manager_voice_msg_api",
        new=AsyncMock(return_value=replay_resp),
    ):
        await handler.handle(
            conn,
            {
                "type": "voice_msg",
                "action": "add_friends",
                "request_id": "f-replay-1",
                "macs": ["02:00:00:00:00:02"],
            },
        )
        await asyncio.gather(*list(handler._background_tasks))

    assert spoken == []

    # 2. E2E 模式下 tts_broadcast 直接走 session.speak_now
    await handler.handle(
        conn,
        {
            "type": "voice_msg",
            "action": "tts_broadcast",
            "request_id": "tts-e2e-1",
            "text": "留言已发出。",
        },
    )
    await asyncio.gather(*list(handler._background_tasks))

    assert spoken == ["留言已发出。"]

