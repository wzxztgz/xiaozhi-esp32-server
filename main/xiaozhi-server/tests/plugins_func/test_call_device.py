import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from httpx._client import AsyncClient

from config.manage_api_client import ManageApiClient
from core.providers.tools.server_plugins.plugin_executor import ServerPluginExecutor
from plugins_func.functions.call_device import call_device
from plugins_func.functions.send_voice_message import handle_friend_confirmation
from plugins_func.register import Action


def _connection(enabled=True):
    return SimpleNamespace(
        config={
            "plugins": {"call_device": {"use_voice_call": True} if enabled else {}},
            "manager-api": {"url": "http://manager/xiaozhi", "secret": "test-secret"},
            "Intent": {"Intent_test": {"functions": ["call_device"]}},
            "selected_module": {"Intent": "Intent_test"},
        },
        device_id="02:00:00:00:00:01",
        headers={"device-id": "02:00:00:00:00:01"},
        session_id="call-session",
        websocket=SimpleNamespace(send=AsyncMock()),
    )


@pytest.mark.asyncio
async def test_voice_tool_calls_manager_api_and_forwards_only_call_metadata(monkeypatch):
    conn = _connection()
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(200, json={"code": 0, "data": {
            "code": "OK", "message": "正在呼叫小蓝。",
            "data": {"call_id": "call_1", "expires_at": "2026-12-15T10:00:30+08:00", "mqtt": "unexpected"},
        }})

    def build_client():
        # conftest replaces the public client with a provider stub.
        return AsyncClient(
            base_url="http://manager/xiaozhi/",
            headers={"Authorization": "Bearer test-secret"},
            transport=httpx.MockTransport(respond),
        )

    monkeypatch.setattr(ManageApiClient, "_instance", SimpleNamespace(_build_client=build_client))
    monkeypatch.setattr(ManageApiClient, "_closed", False)
    tool = ServerPluginExecutor(conn)
    assert "call_device" in tool.get_tools()
    result = await tool.execute(conn, "call_device", {"nicknames": ["小蓝"]})

    assert result.action == Action.RESPONSE
    assert result.response == "正在呼叫小蓝。"
    assert len(requests) == 1
    assert requests[0].method == "POST"
    assert requests[0].url.path == "/xiaozhi/device/voice-call/calls/prepare"
    assert requests[0].headers["authorization"] == "Bearer test-secret"
    payload = json.loads(requests[0].content)
    assert payload == {"requestId": payload["requestId"], "senderMac": conn.device_id, "nicknames": ["小蓝"]}
    assert payload["requestId"].startswith("call-")
    conn.websocket.send.assert_awaited_once()
    assert json.loads(conn.websocket.send.await_args.args[0]) == {
        "type": "voice_call", "action": "call_result", "code": "OK", "session_id": "call-session",
        "data": {"call_id": "call_1", "expires_at": "2026-12-15T10:00:30+08:00"},
    }


@pytest.mark.asyncio
async def test_voice_call_confirmation_reuses_request_id_and_only_sends_receipt_on_success(monkeypatch):
    conn = _connection()
    candidate = [
        {"accountId": "20", "nickname": "小蓝", "phoneSuffix": "0123"},
        {"accountId": "21", "nickname": "小兰", "phoneSuffix": "4567"},
    ]
    post = AsyncMock(side_effect=[
        {"code": "CONFIRM_REQUIRED", "data": {
            "senderAccountId": "10", "resolved": {"土豆": "30"}, "choices": {"小蓝": candidate},
        }},
        {"code": "CALLER_NOT_READY", "message": "本机语聊连接尚未就绪。"},
    ])
    speak = AsyncMock()
    monkeypatch.setattr("plugins_func.functions.send_voice_message.post_manager_voice_msg_api", post)
    monkeypatch.setattr("plugins_func.functions.send_voice_message.speak_direct_text", speak)

    response = await call_device(conn, nicknames=["小蓝", "土豆"])
    assert "呼叫" in response.response
    assert await handle_friend_confirmation(conn, "手机号后四位是零幺二三")
    first, confirmed = [call.args[2] for call in post.await_args_list]
    assert confirmed == {
        **first, "confirmedSenderAccountId": "10", "selectedAccounts": {"小蓝": "20", "土豆": "30"},
    }
    conn.websocket.send.assert_not_awaited()
    speak.assert_awaited_once_with(conn, "本机语聊连接尚未就绪。", record_dialogue=False)


@pytest.mark.asyncio
async def test_legacy_call_stays_on_the_address_book_when_voice_call_is_disabled(monkeypatch):
    conn = _connection(enabled=False)
    legacy = AsyncMock(return_value=httpx.Response(200, json={"code": 0, "data": {}}))
    monkeypatch.setattr("plugins_func.functions.call_device._request_api", legacy)

    result = await call_device(conn, nickname="小蓝")

    assert result.action == Action.NONE
    assert legacy.await_args.kwargs["params"] == {"callerMac": conn.device_id, "nickname": "小蓝"}
    assert legacy.await_args.args[0] == "http://manager/xiaozhi/device/address-book/call"
    conn.websocket.send.assert_not_awaited()
