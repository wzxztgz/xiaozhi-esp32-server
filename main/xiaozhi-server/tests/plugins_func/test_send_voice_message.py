"""测试发留言 Function Call 插件（单人/多人昵称提取、转发 upload_auth 及直接 TTS 回复）"""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

from plugins_func.functions.send_voice_message import (
    SEND_VOICE_MESSAGE_FUNCTION_DESC,
    handle_friend_confirmation,
    remove_voice_message_friend,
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


def _pending(choices, resolved=None):
    return {
        "code": "CONFIRM_REQUIRED",
        "data": {"senderAccountId": "10", "choices": choices, "resolved": resolved or {}},
    }


def _candidate(account, name, suffix=""):
    return {"accountId": account, "nickname": name, "phoneSuffix": suffix}


@pytest.mark.asyncio
async def test_send_waits_for_all_choices_and_rejects_a_shared_suffix():
    conn = _make_conn()
    choices = {
        "小蓝": [_candidate("20", "小蓝", "1111"), _candidate("21", "小兰", "0123"),
               _candidate("22", "小蓝", "1111")],
        "小陈": [_candidate("30", "小陈", "2233"), _candidate("31", "小臣")],
    }
    post = AsyncMock(side_effect=[
        _pending(choices, {"土豆": "50"}),
        {"code": "OK", "data": {"upload": {"token": "once"}}},
    ])
    module = "plugins_func.functions.send_voice_message"
    with patch(f"{module}.post_manager_voice_msg_api", post), patch(f"{module}.speak_direct_text", AsyncMock()) as speak:
        res = await send_voice_message(conn, ["小蓝", "土豆", "小陈"])
        assert "0 1 2 3" in res.response
        assert "1 1 1 1" not in res.response
        assert await handle_friend_confirmation(conn, "1111")
        assert "没有选定好友" in speak.await_args.args[1]
        assert await handle_friend_confirmation(conn, "手机号后四位是零幺二三")
        assert "小陈" in speak.await_args.args[1]
        assert post.await_count == 1
        assert conn.sent_frames == []
        assert await handle_friend_confirmation(conn, "尾号2233的那位")
        assert not await handle_friend_confirmation(conn, "尾号2233")

    assert post.await_count == 2
    assert post.await_args.args[2]["selectedAccounts"] == {"小蓝": "21", "土豆": "50", "小陈": "30"}
    assert [frame["action"] for frame in conn.sent_frames] == ["upload_auth"]


@pytest.mark.asyncio
@pytest.mark.parametrize("reply,expired,commits", [
    ("取消", False, False),
    ("确认删除", True, False),
    ("确认删除", False, True),
])
async def test_delete_friend_requires_confirmation(reply, expired, commits):
    conn = _make_conn()
    post = AsyncMock(side_effect=[_pending({"土豆": [_candidate("50", "土豆")]}), {"code": "OK"}])
    module = "plugins_func.functions.send_voice_message"
    with patch(f"{module}.post_manager_voice_msg_api", post), patch(f"{module}.speak_direct_text", AsyncMock()):
        res = await remove_voice_message_friend(conn, "土豆")
        assert "确认删除" in res.response
        assert post.await_count == 1
        if expired:
            conn.voice_msg_confirmation.expires_at = 0
        assert await handle_friend_confirmation(conn, reply)

    assert post.await_count == 1 + commits
    assert post.await_args.args[1] == "/device/voice-msg/friends/remove"
    if commits:
        assert post.await_args.args[2]["selectedAccounts"] == {"土豆": "50"}
    assert conn.voice_msg_confirmation is None
    assert conn.sent_frames == []
