"""发送好友语音留言工具（纯 Function Call 识别单人/多人昵称，不走关键字匹配）"""
from typing import List, TYPE_CHECKING

from config.logger import setup_logging
from core.handle.voice_msg_helper import (
    get_device_mac,
    post_manager_voice_msg_api,
    send_voice_msg_event,
)
from plugins_func.register import Action, ActionResponse, ToolType, register_function

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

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
    sender_mac = get_device_mac(conn)
    if not sender_mac:
        return ActionResponse(action=Action.RESPONSE, response="无法获取本机设备信息，暂时不能发留言。")

    target_nicknames = _clean_nicknames(nicknames)
    if not target_nicknames:
        return ActionResponse(action=Action.RESPONSE, response="请告诉我要给哪位好友发留言。")

    try:
        resp_data = await post_manager_voice_msg_api(
            conn,
            "/device/voice-msg/messages/prepare",
            {"senderMac": sender_mac, "nicknames": target_nicknames},
        )
    except Exception as exc:
        logger.bind(tag=TAG).error(f"申请发送语音留言失败: {exc}")
        return ActionResponse(action=Action.RESPONSE, response="现在还确认不了结果。")

    if not isinstance(resp_data, dict):
        return ActionResponse(action=Action.RESPONSE, response="留言服务暂不可用，请稍后再试。")

    code = resp_data.get("code") or "INTERNAL"
    message = resp_data.get("message") or ""
    batch_data = resp_data.get("data")

    # 申请到合法上传授权时，先将返回接口数据（含 batch_id 与单次 upload 授权）通过 WebSocket 原样转发给设备端
    if code == "OK" and isinstance(batch_data, dict) and isinstance(batch_data.get("upload"), dict):
        await send_voice_msg_event(
            conn,
            "upload_auth",
            code="OK",
            message=message or "你可以发送这条留言了。",
            data=batch_data,
        )
        return ActionResponse(
            action=Action.RESPONSE,
            response=message or "你可以发送这条留言了。",
        )

    return ActionResponse(
        action=Action.RESPONSE,
        response=message or "你的留言暂时发不出去。",
    )
