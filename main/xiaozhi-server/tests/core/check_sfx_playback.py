import tempfile, asyncio, os, sys, subprocess, threading
from types import SimpleNamespace as Obj
from queue import Queue
from unittest.mock import patch
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
with patch("config.logger.setup_logging"):
    from core.providers.tools.sound_effect import play_effect, Action, ContentType, _audio_url, _translate

async def main():
    import json
    try:
        _audio_url(json.dumps({"kind":"xatom_sfx_v3","audio_url":"http://localhost/admin"}))
        raise AssertionError("invalid URL accepted")
    except ValueError:
        pass
    q=Queue()
    conn=Obj(sentence_id="test",stop_event=threading.Event(),client_abort=False,config={},
             intent_type="intent_llm",tts=Obj(tts_text_queue=q,store_tts_text=lambda *_:None))
    prompt="蒸汽火车缓慢驶过雪山"
    from unittest.mock import AsyncMock
    import core.providers.tools.sound_effect as effect
    from contextlib import asynccontextmanager
    cancelled=asyncio.Event()
    async def slow(**kwargs):
        try:
            await asyncio.sleep(20)
        finally:
            cancelled.set()
    @asynccontextmanager
    async def fake_client(**kwargs):
        assert kwargs["max_retries"]==0
        yield Obj(chat=Obj(completions=Obj(create=slow)))
    with patch("openai.AsyncOpenAI",fake_client), patch.dict(os.environ,{"ELEVENLABS_TRANSLATION_TIMEOUT":"0.02"}):
        conn.llm=Obj(api_key="fake",base_url="http://unused",model_name="test")
        try:
            await _translate(conn,prompt)
            raise AssertionError("timeout missing")
        except asyncio.TimeoutError:
            assert cancelled.is_set()
    effect._translate=AsyncMock(return_value="A steam train passing a snowy mountain")
    async def call(english):
        assert english=="A steam train passing a snowy mountain"
        return os.environ["SFX_TEST_RESULT"]
    result=await play_effect(conn,call,prompt,intro="听听看。")
    assert result.action==Action.RECORD and q.qsize()==4, result.response
    messages=list(q.queue)
    assert [x.content_type for x in messages]==[ContentType.ACTION,ContentType.TEXT,ContentType.FILE,ContentType.ACTION]
    msg=messages[2]
    assert msg.sentence_id=="test"
    pcm=subprocess.check_output(["ffmpeg","-loglevel","error","-i",msg.content_file,"-ac","1","-ar","16000","-f","s16le","pipe:1"])
    assert 95000<len(pcm)<100000
    msg.temporary_audio_file.cleanup()
    q.queue.clear()
    result=await play_effect(conn,call,prompt,intro="你听，大象是这样叫的。", explanation="大象还会发出低频声音，与远处的同伴交流。")
    messages=list(q.queue)
    assert [x.content_type for x in messages]==[ContentType.ACTION,ContentType.TEXT,ContentType.FILE,ContentType.TEXT,ContentType.ACTION]
    assert messages[1].content_detail=="你听，大象是这样叫的。"
    assert messages[3].content_detail.startswith("大象还会")
    messages[2].temporary_audio_file.cleanup()
    q.queue.clear()
    for intro, explanation in [("Listen to the elephant.", "Elephants also communicate using low-frequency sounds."), ("ゾウの鳴き声を聞いてみましょう。", "ゾウは低い音でも仲間と交流します。"), ("", "")]:
        await play_effect(conn,call,prompt,intro=intro,explanation=explanation)
        messages=list(q.queue)
        assert [m.content_detail for m in messages if m.content_type==ContentType.TEXT]==[v for v in (intro,explanation) if v]
        next(m for m in messages if m.content_type==ContentType.FILE).temporary_audio_file.cleanup()
        q.queue.clear()
    await play_effect(conn,call,prompt,intro="听听看。")
    # Chinese and Japanese descriptions take the translation path; English does not.
    for description in ["大象的叫声", "ゾウの鳴き声"]:
        effect._translate.reset_mock()
        await play_effect(conn,call,description)
        effect._translate.assert_awaited_once_with(conn,description)
    english_call=AsyncMock(return_value=os.environ["SFX_TEST_RESULT"])
    effect._translate.reset_mock()
    await play_effect(conn,english_call,"An elephant trumpeting")
    effect._translate.assert_not_awaited()
    english_call.assert_awaited_once_with("An elephant trumpeting")
    while q.qsize()>4:
        item=q.get()
        if hasattr(item,"temporary_audio_file"): item.temporary_audio_file.cleanup()
    # Keep the original queue size assertions below independent of the extra cases.
    q.queue.clear()
    await play_effect(conn,call,prompt,intro="听听看。")
    async def slow_generation(english):
        await asyncio.sleep(30)
    running=asyncio.create_task(play_effect(conn,slow_generation,prompt))
    await asyncio.sleep(0.01)
    conn.client_abort=True
    await asyncio.wait_for(running,1)
    assert q.qsize()==4
    conn.client_abort=False
    async def busy(english):
        return os.environ["SFX_LIMIT_RESULT"]
    limited=await play_effect(conn,busy,prompt)
    assert limited.action==Action.RESPONSE
    assert limited.response=="现在生成音效的人有点多，稍后再试试吧。"
    assert q.qsize()==4
    print("PASS 429 voice response without queuing another audio file")
    async def changed(english):
        conn.sentence_id="new"
        return await call(english)
    assert (await play_effect(conn,changed,prompt)).action==Action.RECORD
    async def bad(english):
        return "{}"
    assert (await play_effect(conn,bad,prompt)).action==Action.ERROR
    conn.client_abort=True
    assert (await play_effect(conn,call,prompt,intro="听听看。")).action==Action.RECORD
    assert q.qsize()==4
    print("PASS device queue, FFmpeg decode, stale turn, bad ticket, abort")
if __name__=="__main__":
    asyncio.run(main())
