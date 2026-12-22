import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler
TAG = __name__


def isBargeInAllowed(conn: "ConnectionHandler") -> bool:
    """Return whether an external user/device abort may stop current playback."""
    handler = getattr(conn, "voice_activation_handler", None)
    if handler is None:
        return True
    allow = getattr(handler, "_allow_barge_in", None)
    if not callable(allow):
        return False
    try:
        return bool(allow())
    except Exception:
        return False


async def handleAbortMessage(conn: "ConnectionHandler"):
    conn.logger.bind(tag=TAG).info("Abort message received")
    bridge = getattr(conn, "e2e_bridge", None)
    if bridge is not None:
        await bridge.on_device_abort()
    from core.utils.playback_context import mark_state
    mark_state(conn,"stopped")
    # 设置成打断状态，会自动打断llm、tts任务
    conn.close_after_chat = False
    conn.client_abort = True
    conn.tts_epoch = getattr(conn, "tts_epoch", 0) + 1
    conn.clear_queues()
    # 打断客户端说话状态
    await conn.websocket.send(
        json.dumps({"type": "tts", "state": "stop", "session_id": conn.session_id})
    )
    conn.clearSpeakStatus()
    conn.logger.bind(tag=TAG).info("Abort message received-end")
