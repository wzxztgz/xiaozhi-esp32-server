"""好友关系与语音留言 WebSocket 消息处理器（加好友 + 接收留言设备预留 TTS 播报接口）"""
import asyncio
import json
from typing import Any, Dict, TYPE_CHECKING

from config.logger import setup_logging

from core.handle.textMessageHandler import TextMessageHandler
from core.handle.textMessageType import TextMessageType
from core.handle.voice_msg_helper import (
    format_incoming_messages_context,
    get_device_mac,
    post_manager_voice_msg_api,
    sanitize_broadcast_text,
    send_voice_msg_event,
    speak_direct_text,
)

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__
logger = setup_logging()


class VoiceMsgMessageHandler(TextMessageHandler):
    """处理设备上报的 type=voice_msg 消息"""

    def __init__(self) -> None:
        super().__init__()
        self._background_tasks: set[asyncio.Task] = set()

    @property
    def message_type(self) -> TextMessageType:
        return TextMessageType.VOICE_MSG

    def _spawn(self, coro) -> asyncio.Task:
        task = asyncio.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    async def handle(self, conn: "ConnectionHandler", msg_json: Dict[str, Any]) -> None:
        logger.bind(tag=TAG).info(
            "设备语音留言上行: " + json.dumps(msg_json, ensure_ascii=False)
        )
        action = str(msg_json.get("action") or "").strip()
        if action == "add_friends":
            self._spawn(self._handle_add_friends(conn, msg_json))
        elif action == "tts_broadcast":
            self._spawn(self._handle_tts_broadcast(conn, msg_json))
        else:
            await send_voice_msg_event(
                conn,
                "error",
                request_id=msg_json.get("request_id"),
                code="BAD_REQUEST",
                message="不支持的 voice_msg action",
            )

    async def _handle_add_friends(
        self, conn: "ConnectionHandler", msg_json: Dict[str, Any]
    ) -> None:
        request_id = msg_json.get("request_id")
        caller_mac = get_device_mac(conn)
        raw_macs = msg_json.get("macs")

        if not caller_mac or not isinstance(raw_macs, list):
            await send_voice_msg_event(
                conn,
                "add_friends_result",
                request_id=request_id,
                code="BAD_REQUEST",
                message="参数不合法",
            )
            return

        macs = [str(m).strip() for m in raw_macs if isinstance(m, str) and m.strip()]
        if not macs:
            await send_voice_msg_event(
                conn,
                "add_friends_result",
                request_id=request_id,
                code="BAD_REQUEST",
                message="待添加设备MAC列表不能为空",
            )
            return

        payload: Dict[str, Any] = {
            "callerMac": caller_mac,
            "macs": macs,
        }
        if isinstance(request_id, str) and request_id.strip():
            payload["requestId"] = request_id.strip()

        try:
            data = await post_manager_voice_msg_api(
                conn, "/device/voice-msg/friends/add", payload
            )
        except Exception as exc:
            conn.logger.bind(tag=TAG).error(f"调用加好友接口异常: {exc}")
            await send_voice_msg_event(
                conn,
                "add_friends_result",
                request_id=request_id,
                code="COMMIT_UNCERTAIN",
                message="现在还确认不了结果。",
            )
            await speak_direct_text(conn, "现在还确认不了结果。", record_dialogue=True)
            return

        if not isinstance(data, dict):
            await send_voice_msg_event(
                conn,
                "add_friends_result",
                request_id=request_id,
                code="SERVICE_UNAVAILABLE",
                message="现在还确认不了结果。",
            )
            await speak_direct_text(conn, "现在还确认不了结果。", record_dialogue=True)
            return

        code = data.get("code") or "INTERNAL"
        message = data.get("message") or ""
        should_broadcast = bool(data.get("shouldBroadcast", False))
        results = data.get("results") or []

        await send_voice_msg_event(
            conn,
            "add_friends_result",
            request_id=request_id,
            code=code,
            message=message,
            data={"results": results},
        )

        if should_broadcast and message:
            await speak_direct_text(conn, message, record_dialogue=True)

    async def _handle_tts_broadcast(
        self, conn: "ConnectionHandler", msg_json: Dict[str, Any]
    ) -> None:
        """预留给接收留言设备（收到 MQTT message.available 等场景）主动请求服务端 TTS 播报"""
        request_id = msg_json.get("request_id")
        cleaned_text = sanitize_broadcast_text(msg_json.get("text"))
        if not cleaned_text:
            await send_voice_msg_event(
                conn,
                "tts_broadcast_result",
                request_id=request_id,
                code="BAD_REQUEST",
                message="播报内容不能为空",
            )
            return

        record_dialogue = bool(msg_json.get("record_dialogue", True))
        extra_data = msg_json.get("data") if isinstance(msg_json.get("data"), dict) else None
        dialogue_context = format_incoming_messages_context(extra_data)

        ok = await speak_direct_text(
            conn,
            cleaned_text,
            dialogue_context=dialogue_context,
            record_dialogue=record_dialogue,
        )
        if ok:
            await send_voice_msg_event(
                conn,
                "tts_broadcast_result",
                request_id=request_id,
                code="OK",
                message="已提交播报",
            )
        else:
            await send_voice_msg_event(
                conn,
                "tts_broadcast_result",
                request_id=request_id,
                code="TTS_UNAVAILABLE",
                message="语音合成服务尚未就绪",
            )
