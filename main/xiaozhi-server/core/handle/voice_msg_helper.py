"""好友关系与语音留言 WebSocket 辅助模块（下行 JSON 转发与直接 TTS 播报）"""
import asyncio
import json
import re
import time
import uuid
from typing import Any, Dict, Optional, TYPE_CHECKING

import httpx
from config.logger import setup_logging
from core.handle.sendAudioHandle import send_stt_message
from core.providers.tts.dto.dto import ContentType, SentenceType, TTSMessageDTO
from core.utils.dialogue import Message

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()

_CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]+")
_MAX_BROADCAST_CHARS = 500


def get_device_mac(conn: "ConnectionHandler") -> Optional[str]:
    """获取当前 WebSocket 连接设备的 MAC 地址"""
    mac = getattr(conn, "device_id", None)
    if mac:
        return str(mac).strip()
    headers = getattr(conn, "headers", None) or {}
    raw = headers.get("device-id")
    return str(raw).strip() if raw else None


def sanitize_broadcast_text(text: Any) -> str:
    """清理控制字符并限制单次 TTS 播报文本长度"""
    if not isinstance(text, str):
        return ""
    cleaned = _CONTROL_CHARS_RE.sub("", text).strip()
    if len(cleaned) > _MAX_BROADCAST_CHARS:
        cleaned = cleaned[:_MAX_BROADCAST_CHARS]
    return cleaned


async def send_voice_msg_event(conn: "ConnectionHandler", action: str, **fields: Any) -> bool:
    """通过当前设备 WebSocket 发送 type=voice_msg 的 JSON 消息"""
    ws = getattr(conn, "websocket", None)
    if ws is None:
        return False
    payload: Dict[str, Any] = {
        "type": "voice_msg",
        "action": action,
    }
    session_id = getattr(conn, "session_id", None)
    if session_id:
        payload["session_id"] = session_id
    for key, val in fields.items():
        if val is not None:
            payload[key] = val
    text = json.dumps(payload, ensure_ascii=False)
    logger.bind(tag=TAG).info(f"设备语音留言下行: {text}")
    try:
        await ws.send(text)
        return True
    except Exception as exc:
        logger.bind(tag=TAG).warning(f"发送 voice_msg({action}) 失败: {text} err={exc}")
        return False


async def send_voice_call_result(conn: "ConnectionHandler", data: Dict[str, Any]) -> bool:
    """向主叫下发受理回执，媒体授权由语聊服务通过 MQTT 下发。"""
    ws = getattr(conn, "websocket", None)
    if ws is None:
        return False
    metadata = {"call_id": data["call_id"]}
    if isinstance(data.get("expires_at"), str):
        metadata["expires_at"] = data["expires_at"]
    payload = {"type": "voice_call", "action": "call_result", "code": "OK", "data": metadata}
    if session_id := getattr(conn, "session_id", None):
        payload["session_id"] = session_id
    try:
        await ws.send(json.dumps(payload, ensure_ascii=False))
        return True
    except Exception as exc:
        logger.bind(tag=TAG).warning(f"发送语聊呼叫回执失败: {type(exc).__name__}")
        return False


def format_incoming_messages_context(data: Optional[Dict[str, Any]]) -> Optional[str]:
    """提取收到留言提醒时的非敏感标识（message_id / sender_account_id / sender_nickname），供后续用户口头确认收听时关联上下文"""
    if not isinstance(data, dict):
        return None
    messages = data.get("messages")
    if not isinstance(messages, list) or not messages:
        return None
    items = []
    for item in messages[:10]:
        if not isinstance(item, dict):
            continue
        msg_id = str(item.get("message_id") or "").strip()
        if not msg_id:
            continue
        sender = item.get("sender") if isinstance(item.get("sender"), dict) else item
        sender_acc = str(sender.get("account_id") or sender.get("sender_account_id") or "").strip()
        sender_nick = str(sender.get("sender_nickname") or "").strip()
        parts = [f"message_id={msg_id}"]
        if sender_nick:
            parts.append(f"sender_nickname={sender_nick}")
        if sender_acc:
            parts.append(f"sender_account_id={sender_acc}")
        items.append("(" + ", ".join(parts) + ")")
    if not items:
        return None
    return "[当前待收听留言上下文: " + "; ".join(items) + "]"


async def speak_direct_text(
    conn: "ConnectionHandler",
    text: str,
    dialogue_context: Optional[str] = None,
    record_dialogue: bool = True,
    wait_tts_seconds: float = 3.0,
) -> bool:
    """不经过 LLM，直接使用当前设备角色音色下放 TTS 音频播报（兼容普通模式与 E2E 模式）"""
    cleaned = sanitize_broadcast_text(text)
    if not cleaned:
        return False

    conn.last_activity_time = time.time() * 1000

    # E2E 实时语音模式优先走会话直接播报
    if getattr(conn, "ete_active", False) and getattr(conn, "e2e_bridge", None) is not None:
        deadline = time.monotonic() + max(0.0, wait_tts_seconds)
        attempts = 0
        max_attempts = max(1, int(wait_tts_seconds / 0.05) + 5)
        while time.monotonic() < deadline and attempts < max_attempts:
            if getattr(conn.e2e_bridge, "session", None) is not None:
                break
            attempts += 1
            await asyncio.sleep(0.05)
        session = getattr(conn.e2e_bridge, "session", None)
        if session is not None:
            await session.speak_now(cleaned)
            _append_dialogue(conn, cleaned, dialogue_context, record_dialogue)
            return True

    # 普通模式：若设备刚从空闲态收到留言通知唤醒建连，最多等待 TTS 初始化完成
    deadline = time.monotonic() + max(0.0, wait_tts_seconds)
    attempts = 0
    max_attempts = max(1, int(wait_tts_seconds / 0.05) + 5)
    while time.monotonic() < deadline and attempts < max_attempts:
        if getattr(conn, "tts", None) is not None:
            break
        attempts += 1
        await asyncio.sleep(0.05)

    tts = getattr(conn, "tts", None)
    if tts is None:
        logger.bind(tag=TAG).warning("TTS 尚未初始化完成，无法播报提示语")
        return False

    conn.client_abort = False
    conn.sentence_id = uuid.uuid4().hex

    if isinstance(getattr(conn, "config", None), dict):
        await send_stt_message(conn, cleaned)
    elif getattr(conn, "websocket", None) is not None:
        await conn.websocket.send(
            json.dumps(
                {
                    "type": "stt",
                    "text": cleaned,
                    "session_id": getattr(conn, "session_id", None),
                },
                ensure_ascii=False,
            )
        )

    tts.store_tts_text(conn.sentence_id, cleaned)
    tts.tts_text_queue.put(
        TTSMessageDTO(
            sentence_id=conn.sentence_id,
            sentence_type=SentenceType.FIRST,
            content_type=ContentType.ACTION,
        )
    )
    tts.tts_one_sentence(conn, ContentType.TEXT, content_detail=cleaned)
    tts.tts_text_queue.put(
        TTSMessageDTO(
            sentence_id=conn.sentence_id,
            sentence_type=SentenceType.LAST,
            content_type=ContentType.ACTION,
        )
    )

    _append_dialogue(conn, cleaned, dialogue_context, record_dialogue)
    return True


def _append_dialogue(
    conn: "ConnectionHandler",
    spoken_text: str,
    dialogue_context: Optional[str],
    record_dialogue: bool,
) -> None:
    if not record_dialogue:
        return
    dialogue = getattr(conn, "dialogue", None)
    if dialogue is None:
        return
    content = f"{spoken_text}\n{dialogue_context}" if dialogue_context else spoken_text
    dialogue.put(Message(role="assistant", content=content))


def _format_http_request(request: httpx.Request) -> str:
    """记录请求并隐藏鉴权头。"""
    body = request.content.decode("utf-8", errors="replace")
    headers = {
        key: "[redacted]" if key.lower() == "authorization" else value
        for key, value in request.headers.items()
    }
    return (
        f"method={request.method} url={request.url} "
        f"headers={json.dumps(headers, ensure_ascii=False)} body={body}"
    )


def _format_http_response(response: httpx.Response) -> str:
    headers = {key: value for key, value in response.headers.items()}
    return (
        f"status={response.status_code} "
        f"headers={json.dumps(headers, ensure_ascii=False)} body={response.text}"
    )


async def _post_json(
    client: httpx.AsyncClient, url: str, payload: Dict[str, Any], request_log: Dict[str, str],
    headers=None, timeout_seconds: float = 10.0,
):
    request = client.build_request(
        "POST",
        url,
        json=payload,
        headers=headers,
        timeout=httpx.Timeout(timeout_seconds, connect=3.0),
    )
    request_log["text"] = _format_http_request(request)
    logger.bind(tag=TAG).info(f"留言接口请求: {request_log['text']}")
    return await client.send(request)


async def post_manager_voice_msg_api(
    conn: "ConnectionHandler", endpoint: str, payload: Dict[str, Any], *, timeout_seconds: float = 10.0
) -> Optional[Dict[str, Any]]:
    """优先复用 ManageApiClient 单例请求 manager-api；单测或未初始化单例时回退读取 conn.config['manager-api']"""
    from config.manage_api_client import DeviceBindException, DeviceNotFoundException, ManageApiClient, ManageApiError

    if ManageApiClient._instance is not None and not ManageApiClient._closed:
        response = None
        request_log = {"text": ""}
        try:
            async with ManageApiClient._instance._build_client() as client:
                response = await _post_json(
                    client, endpoint.lstrip("/"), payload, request_log, timeout_seconds=timeout_seconds
                )
                logger.bind(tag=TAG).info(
                    f"留言接口响应: {request_log['text']} {_format_http_response(response)}"
                )
                response.raise_for_status()
                result = response.json()
                if result.get("code") == 10041:
                    raise DeviceNotFoundException(result.get("msg"))
                if result.get("code") == 10042:
                    raise DeviceBindException(result.get("msg"))
                if result.get("code") != 0:
                    raise ManageApiError(result.get("code"), result.get("msg", "未知错误"), result.get("data"))
                return result.get("data")
        except Exception as exc:
            resp_log = f" {_format_http_response(response)}" if response is not None else ""
            logger.bind(tag=TAG).error(f"调用留言接口失败: {request_log['text']}{resp_log} err={exc}")
            raise
        finally:
            if response is not None:
                try:
                    await response.aclose()
                except Exception:
                    pass

    api_config = (getattr(conn, "config", None) or {}).get("manager-api", {})
    api_url = (api_config.get("url") or "").rstrip("/")
    api_secret = api_config.get("secret") or ""
    if not api_url or not api_secret:
        logger.bind(tag=TAG).error(
            f"manager-api 配置缺失: endpoint={endpoint} body={json.dumps(payload, ensure_ascii=False)}"
        )
        return None

    url = f"{api_url}/{endpoint.lstrip('/')}"
    headers = {
        "Accept": "application/json",
        "Authorization": f"Bearer {api_secret}",
    }
    response = None
    request_log = {"text": ""}
    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, connect=3.0), trust_env=False) as client:
            response = await _post_json(client, url, payload, request_log, headers, timeout_seconds)
            logger.bind(tag=TAG).info(
                f"留言接口响应: {request_log['text']} {_format_http_response(response)}"
            )
            response.raise_for_status()
            body = response.json()
    except Exception as exc:
        resp_log = f" {_format_http_response(response)}" if response is not None else ""
        logger.bind(tag=TAG).error(f"调用留言接口失败: {request_log['text']}{resp_log} err={exc}")
        raise
    if body.get("code") != 0:
        logger.bind(tag=TAG).warning(
            f"manager-api 返回非0状态: {request_log['text']} code={body.get('code')} msg={body.get('msg')}"
        )
        return None
    return body.get("data")
