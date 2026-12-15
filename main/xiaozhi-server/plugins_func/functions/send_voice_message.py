"""处理好友留言、呼叫和删除，并在服务端消费确认回复。"""
import re
import time
import unicodedata
import uuid
from collections import Counter
from dataclasses import dataclass
from typing import List, TYPE_CHECKING

from config.logger import setup_logging
from core.handle.voice_msg_helper import (
    get_device_mac,
    post_manager_voice_msg_api,
    send_voice_call_result,
    send_voice_msg_event,
    speak_direct_text,
)
from plugins_func.register import Action, ActionResponse, ToolType, register_function

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()
CONFIRM_TIMEOUT_SECONDS = 60
PREPARE_ENDPOINT = "/device/voice-msg/messages/prepare"
REMOVE_ENDPOINT = "/device/voice-msg/friends/remove"
CALL_ENDPOINT = "/device/voice-call/calls/prepare"

# 保持 Schema 极简且完全静态，确保大模型每轮对话 KV 前缀缓存稳定命中，不影响日常对话响应延迟
SEND_VOICE_MESSAGE_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "send_voice_message",
        "description": (
            "给一个或多个好友发送离线语音留言。"
            "仅当用户明确要求给某人发留言、留个言或发语音消息时调用；日常对话用direct_answer，实时语音通话用call_device。"
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "nicknames": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "目标好友称呼列表，支持单人或多人，例如['小蓝']或['小蓝','土豆']",
                },
            },
            "required": ["nicknames"],
        },
    },
}

REMOVE_FRIEND_FUNCTION_DESC = {
    "type": "function",
    "function": {
        "name": "remove_voice_message_friend",
        "description": "仅当用户明确要求从语音留言好友列表删除一位好友时调用。调用后由服务端询问确认。",
        "parameters": {
            "type": "object",
            "properties": {
                "nickname": {"type": "string", "description": "用户要删除的一位好友的称呼"},
            },
            "required": ["nickname"],
        },
    },
}


@dataclass
class FriendConfirmation:
    endpoint: str
    payload: dict
    choices: dict
    selected: dict
    expires_at: float

    def prompt(self):
        query, candidates = next(iter(self.choices.items()))
        if len(candidates) == 1:
            return f"确定删除好友{candidates[0]['nickname']}吗？请说确认删除，或说取消。"

        suffixes = unique_suffixes(candidates)
        labels = "，或者".join(" ".join(suffix) for suffix in suffixes)
        if len(labels) > 45:
            return f"有多位好友符合{query}，请直接说要选的好友手机号后四位，或说取消。"
        missing = "。还有好友的尾号无法区分" if len(suffixes) < len(candidates) else ""
        action = {REMOVE_ENDPOINT: "删除", CALL_ENDPOINT: "呼叫"}.get(self.endpoint, "发留言给")
        return f"{query}匹配到多位好友，可区分的手机号尾号有{labels}{missing}。请说要{action}的那位好友的手机号后四位，或说取消。"


def unique_suffixes(candidates):
    suffixes = [candidate["phoneSuffix"] for candidate in candidates]
    counts = Counter(suffixes)
    return {
        candidate["phoneSuffix"]: candidate["accountId"]
        for candidate in candidates
        if candidate["phoneSuffix"] and counts[candidate["phoneSuffix"]] == 1
    }


def _clean_nicknames(nicknames) -> List[str]:
    """仅做类型校验、首尾空白清理与保序去重，不做任何关键字或正则切分"""
    if isinstance(nicknames, str):
        raw_items = [nicknames]
    elif isinstance(nicknames, list):
        raw_items = nicknames
    else:
        return []

    cleaned: List[str] = []
    seen = set()
    for item in raw_items:
        if not isinstance(item, str):
            continue
        name = item.strip()
        if name and name not in seen:
            seen.add(name)
            cleaned.append(name)
    return cleaned


@register_function("send_voice_message", SEND_VOICE_MESSAGE_FUNCTION_DESC, ToolType.SYSTEM_CTL)
async def send_voice_message(conn: "ConnectionHandler", nicknames: List[str]):
    target_nicknames = _clean_nicknames(nicknames)
    if not target_nicknames:
        return ActionResponse(action=Action.RESPONSE, response="请告诉我要给哪位好友发留言。")
    return await _start_friend_operation(conn, PREPARE_ENDPOINT, target_nicknames)


@register_function("remove_voice_message_friend", REMOVE_FRIEND_FUNCTION_DESC, ToolType.SYSTEM_CTL)
async def remove_voice_message_friend(conn: "ConnectionHandler", nickname: str):
    if not isinstance(nickname, str) or not nickname.strip():
        return ActionResponse(action=Action.RESPONSE, response="请告诉我要删除哪位好友。")
    return await _start_friend_operation(conn, REMOVE_ENDPOINT, [nickname.strip()])


async def prepare_voice_call(conn: "ConnectionHandler", nicknames):
    target_nicknames = _clean_nicknames(nicknames)
    if not target_nicknames:
        return ActionResponse(action=Action.RESPONSE, response="请告诉我要呼叫哪位好友。")
    return await _start_friend_operation(conn, CALL_ENDPOINT, target_nicknames)


async def _start_friend_operation(conn, endpoint, nicknames):
    sender_mac = get_device_mac(conn)
    if not sender_mac:
        return ActionResponse(action=Action.RESPONSE, response="无法获取本机设备信息。")

    pending = getattr(conn, "voice_msg_confirmation", None)
    if pending and time.monotonic() < pending.expires_at:
        return ActionResponse(action=Action.RESPONSE, response=pending.prompt())
    conn.voice_msg_confirmation = None
    payload = {"senderMac": sender_mac, "nicknames": nicknames}
    if endpoint == CALL_ENDPOINT:
        payload["requestId"] = f"call-{uuid.uuid4().hex}"
    response = await _request_friend_operation(conn, endpoint, payload)
    return ActionResponse(action=Action.RESPONSE, response=response)


async def _request_friend_operation(conn, endpoint, payload):
    if getattr(conn, "voice_msg_request_in_flight", False):
        return "正在处理好友操作，请稍等。"
    conn.voice_msg_request_in_flight = True
    try:
        return await _perform_friend_operation(conn, endpoint, payload)
    except Exception as exc:
        logger.bind(tag=TAG).error(f"处理好友操作失败: endpoint={endpoint} err={exc}")
        return "现在还确认不了结果。"
    finally:
        conn.voice_msg_request_in_flight = False


async def _perform_friend_operation(conn, endpoint, payload):
    if endpoint == CALL_ENDPOINT:
        resp_data = await post_manager_voice_msg_api(conn, endpoint, payload, timeout_seconds=30.0)
    else:
        resp_data = await post_manager_voice_msg_api(conn, endpoint, payload)
    if not isinstance(resp_data, dict):
        return "语聊服务暂不可用，请稍后再试。" if endpoint == CALL_ENDPOINT else "留言服务暂不可用，请稍后再试。"

    code = resp_data.get("code") or "INTERNAL"
    message = resp_data.get("message") or ""
    data = resp_data.get("data")

    if code == "CONFIRM_REQUIRED":
        for query, candidates in data["choices"].items():
            if len(candidates) > 1 and not unique_suffixes(candidates):
                return f"有多位好友符合{query}，手机号尾号无法区分。这次操作已取消。"
        pending = FriendConfirmation(
            endpoint,
            {**payload, "confirmedSenderAccountId": data["senderAccountId"]},
            data["choices"].copy(),
            data["resolved"].copy(),
            time.monotonic() + CONFIRM_TIMEOUT_SECONDS,
        )
        conn.voice_msg_confirmation = pending
        return pending.prompt()

    if endpoint == CALL_ENDPOINT:
        if code != "OK":
            return message or "语聊服务暂不可用，请稍后再试。"
        call_id = data.get("call_id") if isinstance(data, dict) else None
        if not isinstance(call_id, str) or not call_id.strip():
            return "现在还确认不了呼叫结果。"
        if not await send_voice_call_result(conn, data):
            return "呼叫已提交，但本机暂未收到呼叫信息。"
        return message or "呼叫已发起，请等待对方接听。"

    # 申请到合法上传授权时，先将返回接口数据（含 batch_id 与单次 upload 授权）通过 WebSocket 原样转发给设备端
    if (endpoint == PREPARE_ENDPOINT and code == "OK"
            and isinstance(data, dict) and isinstance(data.get("upload"), dict)):
        await send_voice_msg_event(
            conn,
            "upload_auth",
            code="OK",
            message=message or "你可以发送这条留言了。",
            data=data,
        )
        return message or "你可以发送这条留言了。"

    return message or "留言好友操作暂时无法完成。"


async def handle_friend_confirmation(conn, text, stop_upstream=None):
    pending = getattr(conn, "voice_msg_confirmation", None)
    if pending is None:
        return False

    from core.handle.voice_activation import compact_text, digits_from_text, spoken_digits_only, unwrap_user_text

    reply = compact_text(unicodedata.normalize("NFKC", unwrap_user_text(text)))
    cancel = reply in {
        "取消", "算了", "不要了", "取消发送", "不发了", "不要发了", "取消删除", "不删了", "别删了",
        "取消呼叫", "不打了", "不呼叫了",
    }
    suffix_reply = re.fullmatch(
        r"(?:选)?(?:(?:手机(?:号|号码)?)?(?:尾号|后四位)(?:是|为)?)?(.+?)(?:的那位|的那个|的|那位|那个)?",
        reply,
    )
    suffix_text = suffix_reply.group(1) if suffix_reply else ""
    digits = digits_from_text(suffix_text) if spoken_digits_only(suffix_text) else ""
    confirm_delete = reply in {"确认删除", "确定删除"}
    if not (cancel or digits or confirm_delete):
        conn.voice_msg_confirmation = None
        return False

    if stop_upstream is not None:
        await stop_upstream()

    if time.monotonic() >= pending.expires_at:
        conn.voice_msg_confirmation = None
        response = "确认已超时，请重新发起操作。"
    elif cancel:
        conn.voice_msg_confirmation = None
        response = "已取消。"
    else:
        query, candidates = next(iter(pending.choices.items()))
        if len(candidates) == 1 and confirm_delete:
            selected = candidates[0]["accountId"]
        else:
            selected = unique_suffixes(candidates).get(digits) if len(candidates) > 1 else None
        if selected is None:
            response = "没有选定好友。" + pending.prompt()
        else:
            pending.selected[query] = selected
            del pending.choices[query]
            if pending.choices:
                pending.expires_at = time.monotonic() + CONFIRM_TIMEOUT_SECONDS
                response = pending.prompt()
            else:
                conn.voice_msg_confirmation = None
                response = await _request_friend_operation(
                    conn, pending.endpoint, {**pending.payload, "selectedAccounts": pending.selected}
                )

    await speak_direct_text(conn, response, record_dialogue=False)
    return True
