"""Prepare AudioLib music for the requesting device."""
import asyncio
import json
from urllib.parse import urlsplit
from plugins_func.register import Action, ActionResponse

TOOL = "play_audiolib_music"

async def play_audiolib(conn, call):
    sid = conn.sentence_id
    epoch = getattr(conn,"tts_epoch",0)
    def cancelled():
        return (conn.client_abort or conn.stop_event.is_set() or conn.sentence_id != sid
                or getattr(conn,"tts_epoch",0) != epoch)
    async def prepare():
        result = await call()
        if not isinstance(result, str):
            if getattr(result, "is_error", getattr(result, "isError", False)):
                raise ValueError("tool failed")
            result = result.content[0].text
        data = json.loads(result)
        if data.get("kind") == "xatom_audiolib_error":
            return ActionResponse(Action.RESPONSE, response="现在音乐服务有点忙，稍后再试试吧。")
        url = urlsplit(data.get("audio_url", ""))
        host = (url.hostname or "").lower()
        if (data.get("kind") != "xatom_audiolib_v1" or url.scheme != "https"
                or url.username or url.password or url.port not in (None, 443)
                or not (host == "audiolib.ai" or host.endswith(".audiolib.ai"))):
            raise ValueError("invalid music URL")
        from core.providers.tts.dto.dto import TTSMessageDTO, ContentType, SentenceType
        if cancelled():
            return ActionResponse(Action.RECORD, result="音乐播放已取消")
        text = "正在播放场景音乐。"
        queue = conn.tts.tts_text_queue
        conn.tts.store_tts_text(sid, text)
        def put(item):
            item.sfx_epoch = epoch
            queue.put(item)
        if conn.intent_type == "intent_llm":
            put(TTSMessageDTO(sid, SentenceType.FIRST, ContentType.ACTION))
        put(TTSMessageDTO(sid, SentenceType.MIDDLE, ContentType.TEXT, content_detail=text))
        media = TTSMessageDTO(sid, SentenceType.MIDDLE, ContentType.AUDIOLIB_STREAM,
                              content_file=url.geturl())
        from core.utils.playback_context import media_marker
        media.media_context = media_marker(conn,"music",data.get("title","Scene music"),
            data.get("library","audio.ambient"),TOOL,"same_category_new_track")
        media.sound_options = dict(expected_sentence_id=sid, expected_epoch=epoch)
        put(media)
        if conn.intent_type == "intent_llm":
            put(TTSMessageDTO(sid, SentenceType.LAST, ContentType.ACTION))
        return ActionResponse(Action.RECORD, result="音乐已加入播放队列", response=text)
    task = None
    try:
        if cancelled():
            return ActionResponse(Action.RECORD, result="音乐播放已取消")
        task = asyncio.create_task(prepare())
        deadline = asyncio.get_running_loop().time() + min(60, int(conn.config.get("tool_call_timeout",30))-1)
        while not cancelled():
            if asyncio.get_running_loop().time() >= deadline:
                raise asyncio.TimeoutError()
            if task.done():
                return task.result()
            await asyncio.wait([task], timeout=0.1)
    except Exception as error:
        conn.logger.bind(tag=__name__).warning(f"AudioLib failed ({type(error).__name__})")
        if not cancelled():
            return ActionResponse(Action.ERROR, response="这次音乐没准备好，稍后再试试吧。")
    finally:
        if task and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    return ActionResponse(Action.RECORD, result="音乐播放已取消")
