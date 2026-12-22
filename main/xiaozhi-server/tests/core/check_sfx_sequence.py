"""Exercise the actual double-stream queue worker with local TTS transport doubles."""
import ast, asyncio, queue, threading, time, uuid, os, traceback
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock

source=Path(__file__).resolve().parents[2]/"core/providers/tts/huoshan_double_stream.py"
tree=ast.parse(source.read_text(encoding="utf-8"))
method=next(n for c in tree.body if isinstance(c,ast.ClassDef) for n in c.body if isinstance(n,ast.FunctionDef) and n.name=="tts_text_priority_thread")
ns=dict(os=os,traceback=traceback,asyncio=asyncio,queue=queue,time=time,uuid=uuid,logger=Mock(),TAG="test",log_perf=Mock())
class Kind:
    FIRST="first"; MIDDLE="middle"; LAST="last"
class Content:
    TEXT="text"; FILE="file"; ACTION="action"
ns.update(SentenceType=Kind,ContentType=Content)
# Worker logging accesses enum .name, use real enums from a tiny local definition.
from enum import Enum
Kind=Enum("Kind","FIRST MIDDLE LAST")
Content=Enum("Content","TEXT FILE AUDIOLIB_STREAM ACTION")
ns.update(SentenceType=Kind,ContentType=Content)
exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),str(source),"exec"),ns)
async def check(interrupt=False, no_intro=False, deferred=True, epoch_only=False):
    events=[]
    worker=Obj(_closed=False,conn=Obj(stop_event=threading.Event(),client_abort=False,sentence_id="turn",loop=asyncio.get_running_loop(),tts_epoch=0),
        tts_text_queue=queue.Queue(),tts_audio_queue=queue.Queue(),_file_intro_finished=threading.Event(),
        _file_playback_pending=False,_perf_text_dequeue_logged=False,tts_timeout=1,before_stop_play_files=[],enable_ws_reuse=True)
    worker.reset_stream_state=lambda:None
    async def start(sid): events.append("start")
    async def text(value,_): events.append(value)
    async def finish(sid):
        events.append("finish")
        if worker._file_playback_pending: worker._file_intro_finished.set()
        else: worker._closed=True
    def stream(path, **options):
        events.append("effect")
        if interrupt:
            if epoch_only: worker.conn.tts_epoch+=1
            else: worker.conn.stop_event.set()
    async def cancel(sid): events.append("cancel")
    worker.cancel_session=cancel
    worker.start_session=start;worker.text_to_speak=text;worker.finish_session=finish
    worker.stream_audio_file=stream
    worker._note_tts_failure=lambda *_:None
    worker._maybe_failover_tts=lambda **_:None
    for kind,content,value in [(Kind.FIRST,Content.ACTION,None),(Kind.MIDDLE,Content.TEXT,"intro"),(Kind.MIDDLE,Content.FILE,None),(Kind.MIDDLE,Content.TEXT,"explanation"),(Kind.LAST,Content.ACTION,None)]:
        if no_intro and value == "intro": continue
        worker.tts_text_queue.put(Obj(sentence_id="turn",sentence_type=kind,content_type=content,content_detail=value,content_file=str(source),defer_speech_session=no_intro and deferred,sfx_epoch=0))
    if epoch_only:
        async def end_when_stale_drained():
            while not (worker.conn.tts_epoch and worker.tts_text_queue.empty()):
                await asyncio.sleep(0.01)
            worker._closed=True
        end=asyncio.create_task(end_when_stale_drained())
    try:
        await asyncio.wait_for(asyncio.to_thread(ns["tts_text_priority_thread"],worker),3)
    finally:
        worker._closed=True
    if epoch_only: await end
    expected=(["effect"] if deferred else ["start","cancel","effect"]) if no_intro else ["start","intro","finish","effect"]
    if not interrupt: expected += ["start","explanation","finish"]
    assert events==expected,events
async def main():
    await check();await check(True);await check(no_intro=True);await check(True,True);await check(no_intro=True,deferred=False);await check(True,epoch_only=True)
    print("PASS double-stream intro -> effect -> new session -> explanation; interruption suppresses explanation")
asyncio.run(main())
