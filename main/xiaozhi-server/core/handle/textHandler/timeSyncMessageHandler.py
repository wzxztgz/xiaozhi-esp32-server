import json
import time
from typing import Dict, Any

from core.handle.textMessageHandler import TextMessageHandler
from core.handle.textMessageType import TextMessageType

TAG = __name__


class TimeSyncMessageHandler(TextMessageHandler):
    """时钟对齐探针处理器（clock.sync）

    设备请求：{"type":"time_sync","id":7,"mono_us":123456789}
    服务端回显：{"type":"time_sync","id":7,"mono_us":123456789,"server_ms":1795617738014}
    """

    @property
    def message_type(self) -> TextMessageType:
        return TextMessageType.TIME_SYNC

    async def handle(self, conn, msg_json: Dict[str, Any]) -> None:
        # 尽早取服务端时间，减少处理耗时对 RTT 的影响
        server_ms = int(time.time() * 1000)
        try:
            response = {
                "type": "time_sync",
                "id": msg_json.get("id"),
                "mono_us": msg_json.get("mono_us"),
                "server_ms": server_ms,
            }
            await conn.websocket.send(json.dumps(response, separators=(",", ":")))
        except Exception as e:
            conn.logger.bind(tag=TAG).error(f"处理time_sync消息时发生错误: {e}")
