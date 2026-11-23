from typing import Dict, Any

from core.handle.abortHandle import handleAbortMessage, isBargeInAllowed
from core.handle.textMessageHandler import TextMessageHandler
from core.handle.textMessageType import TextMessageType


class AbortTextMessageHandler(TextMessageHandler):
    """Abort消息处理器"""

    @property
    def message_type(self) -> TextMessageType:
        return TextMessageType.ABORT

    async def handle(self, conn, msg_json: Dict[str, Any]) -> None:
        if not isBargeInAllowed(conn):
            conn.logger.bind(tag=__name__).info("首次语音配置中忽略外部打断消息")
            return
        await handleAbortMessage(conn)
