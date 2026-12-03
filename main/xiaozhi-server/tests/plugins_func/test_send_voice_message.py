"""测试发留言 Function Call 插件（单人/多人昵称提取、转发 upload_auth 及直接 TTS 回复）"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from plugins_func.functions.send_voice_message import (
    SEND_VOICE_MESSAGE_FUNCTION_DESC,
    send_voice_message,
)
from plugins_func.register import Action, all_function_registry


def _make_conn(mac="02:00:00:00:00:01", session_id="sess-001"):
    sent_frames = []

    async def fake_send(payload: str):
        sent_frames.append(json.loads(payload))

    ws = SimpleNamespace(send=fake_send)
    conn = SimpleNamespace(
        device_id=mac,
        headers={"device-id": mac},
        session_id=session_id,
        websocket=ws,
        config={"manager-api": {"url": "http://127.0.0.1:8002/xiaozhi", "secret": "sec"}},
        sent_frames=sent_frames,
    )
    return conn


def test_send_voice_message_registered_with_static_compact_schema():
    assert "send_voice_message" in all_function_registry
    func_schema = SEND_VOICE_MESSAGE_FUNCTION_DESC["function"]
    assert func_schema["name"] == "send_voice_message"
    assert func_schema["parameters"]["required"] == ["nicknames"]
    assert func_schema["parameters"]["properties"]["nicknames"]["type"] == "array"


@pytest.mark.asyncio
async def test_send_voice_message_multi_friends_forwards_upload_auth_and_returns_response():
    conn = _make_conn()
    mock_api_data = {
        "code": "OK",
        "message": "可以给小蓝、土豆留言。",
        "shouldBroadcast": True,
        "data": {
            "batch_id": "batch_123",
            "sender_account_id": "10",
            "sender_mac": "02:00:00:00:00:01",
            "state": "pending",
            "created_at": "2026-12-02T10:00:00+08:00",
            "results": [
                {
                    "account_id": "20",
                    "receiver_mac": "02:00:00:00:00:02",
                    "status": "pending",
                    "code": "OK",
                    "message": "可以给对方发留言。",
                }
            ],
            "upload": {
                "method": "PUT",
                "url": "https://voice.example.com/v1/audio/uploads/batch_123",
                "token": "upload-tok-xyz",
                "content_type": "application/octet-stream",
                "expires_at": "2026-12-02T10:03:00+08:00",
                "valid_for_seconds": 180,
                "processing_timeout_seconds": 60,
                "max_bytes": 2097152,
                "max_recording_seconds": 30,
            },
        },
    }

    with patch(
        "plugins_func.functions.send_voice_message.post_manager_voice_msg_api",
        new=AsyncMock(return_value=mock_api_data),
    ) as mocked_post:
        # 验证含“和”字的昵称如“小和”不会被关键字切分破坏，原样传给后台
        res = await send_voice_message(conn, nicknames=["小和", "土豆", "小和"])

    mocked_post.assert_awaited_once_with(
        conn,
        "/device/voice-msg/messages/prepare",
        {"senderMac": "02:00:00:00:00:01", "nicknames": ["小和", "土豆"]},
    )
    assert res.action == Action.RESPONSE
    assert res.response == "可以给小蓝、土豆留言。"

    assert len(conn.sent_frames) == 1
    frame = conn.sent_frames[0]
    assert frame["type"] == "voice_msg"
    assert frame["action"] == "upload_auth"
    assert frame["session_id"] == "sess-001"
    assert frame["data"]["batch_id"] == "batch_123"
    assert frame["data"]["upload"]["token"] == "upload-tok-xyz"


@pytest.mark.asyncio
async def test_send_voice_message_no_valid_targets_does_not_forward_upload_auth():
    conn = _make_conn()
    mock_api_data = {
        "code": "NO_VALID_TARGETS",
        "message": "你的留言暂时发不出去。",
        "shouldBroadcast": True,
        "data": None,
    }

    with patch(
        "plugins_func.functions.send_voice_message.post_manager_voice_msg_api",
        new=AsyncMock(return_value=mock_api_data),
    ):
        res = await send_voice_message(conn, nicknames=["土豆"])

    assert res.action == Action.RESPONSE
    assert res.response == "你的留言暂时发不出去。"
    assert conn.sent_frames == []
