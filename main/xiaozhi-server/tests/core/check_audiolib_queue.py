import asyncio,json,sys,threading
from pathlib import Path
from types import SimpleNamespace as Obj
from queue import Queue
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
with patch("config.logger.setup_logging"):
    from core.providers.tools.audiolib_music import play_audiolib,Action
from core.providers.tts.dto.dto import ContentType
async def main():
    q=Queue()
    conn=Obj(sentence_id="a",tts_epoch=0,client_abort=False,stop_event=threading.Event(),config={"tool_call_timeout":65},logger=Obj(bind=lambda **_:Obj(warning=lambda *_:None)),intent_type="intent_llm",tts=Obj(tts_text_queue=q,store_tts_text=lambda *_:None))
    payload={"kind":"xatom_audiolib_v1","audio_url":"https://cdn.audiolib.ai/a.mp3","title":"Focus","library":"audio.focus"}
    async def call():return json.dumps(payload)
    response=await play_audiolib(conn,call)
    assert response.action==Action.RECORD and q.qsize()==4
    media=list(q.queue)[2]
    assert media.content_type==ContentType.AUDIOLIB_STREAM
    assert media.content_file==payload["audio_url"] and media.media_context["tool"]=="play_audiolib_music"
    assert media.sound_options["expected_epoch"]==0 and not hasattr(conn,"recent_playback")
    async def sdk():return Obj(content=[Obj(text=json.dumps(payload))],is_error=False)
    assert (await play_audiolib(conn,sdk)).action==Action.RECORD
    count=q.qsize()
    async def stale():conn.sentence_id="b";return json.dumps(payload)
    assert (await play_audiolib(conn,stale)).action==Action.RECORD and q.qsize()==count
    async def epoch():conn.tts_epoch+=1;return json.dumps(payload)
    assert (await play_audiolib(conn,epoch)).action==Action.RECORD and q.qsize()==count
    closed=asyncio.Event()
    async def slow():
        try:await asyncio.sleep(30)
        finally:closed.set()
    task=asyncio.create_task(play_audiolib(conn,slow))
    await asyncio.sleep(.02);conn.tts_epoch+=1
    await asyncio.wait_for(task,1)
    assert closed.is_set() and q.qsize()==count
    for url in ["http://cdn.audiolib.ai/a.mp3","https://evil.example/a.mp3","https://user:password@cdn.audiolib.ai/a.mp3"]:
        async def bad():return json.dumps({**payload,"audio_url":url})
        assert (await play_audiolib(conn,bad)).action==Action.ERROR
    async def busy():return json.dumps({"kind":"xatom_audiolib_error","code":"rate_limited"})
    assert (await play_audiolib(conn,busy)).action==Action.RESPONSE
    assert q.qsize()==count
    print("PASS stream enqueue, SDK result, media metadata, stale turn/epoch, cancellation, unsafe URLs and 429")
asyncio.run(main())
