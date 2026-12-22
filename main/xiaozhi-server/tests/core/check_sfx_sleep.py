"""Persistent reuse, cancellation and real FFmpeg looping without paid API calls."""
import ast, asyncio, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
from queue import Queue
from types import SimpleNamespace as Obj
from unittest.mock import patch, AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
with patch("config.logger.setup_logging"):
    from core.providers.tools import sound_effect as effect
from core.providers.tools.sound_library import SoundLibrary, SoundLease, owner_key, _initialized
from core.providers.tts.dto.dto import ContentType

# Exercise the production FFmpeg reader, not a replacement loop implementation.
source=Path(__file__).resolve().parents[2]/"core/utils/util.py"
tree=ast.parse(source.read_text(encoding="utf-8"))
node=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="_audio_to_data_stream_inner")
ns=dict(subprocess=subprocess,tempfile=tempfile,threading=threading,AudioSegment=Obj(converter="ffmpeg"))
ns["pcm_to_data_stream"]=lambda chunk,is_opus,callback,*_:callback(chunk)
exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),str(source),"exec"),ns)

def check_stream(path):
    chunks=[]
    def emit(data): chunks.append(data)
    emit.loop_audio=True;emit.duration_seconds=2.1
    ns["_audio_to_data_stream_inner"](str(path),False,emit,16000,None)
    assert sum(map(len,chunks))==67200 # exactly 35 x 60-ms frames
    # Seekable MP3 has encoder-delay metadata; trim after resampling, not timestamps.
    with tempfile.TemporaryDirectory() as folder:
        tagged=Path(folder)/"tagged.mp3"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=3",str(tagged)],check=True)
        actual=[]
        def capture(data): actual.append(len(data))
        capture.loop_audio=True;capture.duration_seconds=12
        ns["_audio_to_data_stream_inner"](str(tagged),False,capture,16000,None)
        assert sum(actual)==384000
    count=0
    def cancelled(): return count>=8
    def endless(data):
        nonlocal count
        count+=1
    endless.loop_audio=True;endless.cancelled=cancelled
    started=time.monotonic()
    try: ns["_audio_to_data_stream_inner"](str(path),False,endless,16000,None)
    except InterruptedError: pass
    else: raise AssertionError("Indefinite loop did not cancel")
    assert count==8 and time.monotonic()-started<3

def check_playback_worker(library, owner):
    from unittest.mock import Mock
    base=source.parents[1]/"providers/tts/base.py"
    tree=ast.parse(base.read_text(encoding="utf-8"))
    method=next(n for c in tree.body if isinstance(c,ast.ClassDef) for n in c.body if isinstance(n,ast.FunctionDef) and n.name=="stream_audio_file")
    scope=dict(os=os,time=time,log_perf=Mock())
    exec(compile(ast.fix_missing_locations(ast.Module(body=[method],type_ignores=[])),str(base),"exec"),scope)
    for mode in ["timed", "abort", "epoch", "disconnect", "new_turn"]:
        indefinite = mode != "timed"
        lease=library.last(owner)
        q=Queue();received=[];peak=[0];done=threading.Event()
        conn=Obj(sentence_id="play",tts_epoch=0,client_abort=False,stop_event=threading.Event())
        provider=Obj(conn=conn,_closed=False,tts_audio_queue=q)
        def consume():
            while not done.is_set() or not q.empty():
                try:
                    received.append(q.get(timeout=0.02))
                    time.sleep(0.003)
                except Exception: pass
        def emit(data):
            q.put(data);peak[0]=max(peak[0],q.qsize())
        provider.handle_opus=emit
        provider._process_audio_file_stream=lambda path,callback:ns["_audio_to_data_stream_inner"](path,False,callback,16000,None)
        sink=threading.Thread(target=consume);sink.start()
        def cancel():
            if mode=="abort": conn.client_abort=True
            elif mode=="epoch": conn.tts_epoch+=1
            elif mode=="disconnect": conn.stop_event.set()
            elif mode=="new_turn": conn.sentence_id="next"
        timer=threading.Timer(0.15,cancel) if indefinite else None
        if timer: timer.start()
        started=time.monotonic()
        try:
            scope["stream_audio_file"](provider,str(lease.path),loop_audio=True,duration_seconds=None if indefinite else 6.0,lease=lease)
        finally:
            done.set();sink.join(2)
            if timer: timer.join()
        assert peak[0]<=50 and lease.closed and lease.path.exists()
        if indefinite: assert time.monotonic()-started<2
        else: assert sum(map(len,received))==192000
    print("PASS real playback worker: bounded queue <=50 frames, timed drain, abort and lease release")

async def main():
 with tempfile.TemporaryDirectory() as directory:
    library=SoundLibrary(Path(directory)/"library")
    a=Obj(device_id="a");b=Obj(device_id="b")
    raw=subprocess.check_output(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=0.18","-f","mp3","pipe:1"])
    first=library.save(owner_key(a),"帐篷外/轻柔雨声",raw,True)
    assert first.path.name.startswith("帐篷外_轻柔雨声_")
    old=first.path
    new=library.save(owner_key(a),"海浪声",raw,True)
    assert old.exists() # active old playback retains its file
    first.cleanup();assert old.exists()
    assert library.list(owner_key(a))["total"]==2
    assert library.get(owner_key(b),first.item_id) is None
    path=new.path;new.cleanup();assert path.exists()
    assert library.last(owner_key(b)) is None
    orphan=library.audio/"orphan_0123456789ab.mp3";orphan.write_bytes(raw)
    partial=library.audio/"unfinished_0123456789ab.part";partial.write_bytes(b"partial")
    unrelated=library.audio/"notes.mp3";unrelated.write_bytes(raw)
    env={**os.environ,"PYTHONPATH":str(source.parents[2])+os.pathsep+os.getenv("PYTHONPATH","")}
    # Another live instance must not sweep a directory with active/queued playback.
    blocked="from core.providers.tools.sound_library import SoundLibrary; import sys\ntry: SoundLibrary(sys.argv[1])\nexcept RuntimeError: sys.exit(0)\nsys.exit(9)"
    subprocess.run([sys.executable,"-c",blocked,str(library.root)],check=True,env=env)
    assert orphan.exists() and old.exists()
    library.close()
    # Re-open after releasing the process lock to simulate a real restart.
    code="from core.providers.tools.sound_library import SoundLibrary; import sys; x=SoundLibrary(sys.argv[1]).last(sys.argv[2]); assert x and x.path.exists() and x.loop; print(x.path.name)"
    subprocess.run([sys.executable,"-c",code,str(library.root),owner_key(a)],check=True,env={**os.environ,"PYTHONPATH":str(source.parents[2])+os.pathsep+os.getenv("PYTHONPATH","")})
    library=SoundLibrary(library.root)
    assert not orphan.exists() and not partial.exists()
    assert unrelated.exists() and old.exists() and path.exists()
    # Even an uncommitted file held by a live playback lease must survive a sweep.
    held=library.audio/"playing_abcdefabcdef.mp3";held.write_bytes(raw)
    protection=SoundLease(library,"uncommitted",owner_key(a),held.name,"playing",True)
    library._sweep();assert held.exists()
    protection.cleanup();assert not held.exists()
    # Failed housekeeping leaves saved and playing files intact.
    blocked_file=library.audio/"locked_abcdef012345.mp3";blocked_file.write_bytes(raw)
    with patch.object(Path,"unlink",side_effect=PermissionError("held by another reader")):
        library._sweep()
    assert old.exists() and path.exists() and blocked_file.exists()
    library._sweep();assert not blocked_file.exists()
    # Every saved item survives even though only one is the last-played pointer.
    assert library.list(owner_key(a))["total"]==2
    check_stream(path)
    check_playback_worker(library,owner_key(a))
    q=Queue()
    conn=Obj(device_id="a",sentence_id="turn",stop_event=threading.Event(),client_abort=False,config={},intent_type="intent_llm",tts=Obj(tts_text_queue=q,store_tts_text=lambda *_:None))
    never=AsyncMock(side_effect=AssertionError("Replay must not generate"))
    with patch.object(effect,"SoundLibrary",return_value=library):
        result=await effect.play_effect(conn,never,"",operation="replay")
        assert result.action==effect.Action.RECORD
        msg=next(x for x in q.queue if x.content_type==ContentType.FILE)
        assert msg.sound_options["loop_audio"] and msg.sound_options["duration_seconds"] is None
        assert Path(msg.content_file)==path
        msg.temporary_audio_file.cleanup();q.queue.clear()
        await effect.play_effect(conn,never,"",operation="replay",play_duration_minutes=0.035)
        msg=next(x for x in q.queue if x.content_type==ContentType.FILE)
        assert abs(msg.sound_options["duration_seconds"]-2.1)<1e-9
        msg.temporary_audio_file.cleanup();q.queue.clear()
        conn.device_id="b"
        assert (await effect.play_effect(conn,never,"",operation="replay")).action==effect.Action.REQLLM
        never.assert_not_awaited()
    # Test real MCP generation/download -> persisted file -> replay with no second call.
    conn.device_id="a"
    async def paid(prompt): return os.environ["SFX_TEST_RESULT"]
    with patch.object(effect,"SoundLibrary",return_value=library):
        await effect.play_effect(conn,paid,"A train ambience",playback="continuous",sound_name="火车环境声",explanation="must not speak after an endless loop")
        msg=next(x for x in q.queue if x.content_type==ContentType.FILE)
        assert msg.sound_options["loop_audio"]
        assert not any(x.content_type==ContentType.TEXT for x in q.queue)
        assert Path(msg.content_file).name.startswith("火车环境声_")
        msg.temporary_audio_file.cleanup();q.queue.clear()
        await effect.play_effect(conn,never,"",operation="replay")
        assert q.qsize()==3
        saved=library.last(owner_key(conn));previous_path=saved.path;saved.cleanup()
        with patch.object(effect,"_download",AsyncMock(side_effect=ValueError("broken download"))):
            assert (await effect.play_effect(conn,paid,"A train ambience",playback="continuous")).action==effect.Action.ERROR
        saved=library.last(owner_key(conn));assert saved.path==previous_path;saved.cleanup()
        next(x for x in q.queue if x.content_type==ContentType.FILE).temporary_audio_file.cleanup();q.queue.clear()
    # A selected old sound remains selectable and updates only the last-played pointer.
    with patch.object(effect,"SoundLibrary",return_value=library):
        catalog=await effect.play_effect(conn,never,"",operation="list")
        assert json.loads(catalog.result)["total"]>=3
        await effect.play_effect(conn,never,"",operation="replay",sound_id=first.item_id)
        selected=next(x for x in q.queue if x.content_type==ContentType.FILE)
        assert Path(selected.content_file)==old
        selected.temporary_audio_file.cleanup();q.queue.clear()
        latest=library.last(owner_key(conn));assert latest.item_id==first.item_id;latest.cleanup()
        assert path.exists() # changing last-played must not delete other saved sounds
    from core.handle.abortHandle import handleAbortMessage
    conn.client_abort=False;conn.tts_epoch=0;conn.session_id="test-session"
    conn.logger=Obj(bind=lambda **_:Obj(info=lambda *_:None))
    conn.clear_queues=lambda:q.queue.clear()
    conn.clearSpeakStatus=lambda:None
    conn.websocket=Obj(send=AsyncMock())
    await effect.play_effect(conn,never,"",operation="stop")
    assert conn.client_abort and conn.tts_epoch==1 and q.empty()
    conn.websocket.send.assert_awaited_once()
    assert json.loads(conn.websocket.send.call_args.args[0])["state"]=="stop"
    never.assert_not_awaited()
    library.close()
    # Migrate the previous one-sound schema without losing its sound.
    import sqlite3
    legacy_root=Path(directory)/"legacy";legacy_audio=legacy_root/"audio";legacy_audio.mkdir(parents=True)
    legacy_name="旧雨声_abcdef123456.mp3";(legacy_audio/legacy_name).write_bytes(raw)
    db=sqlite3.connect(legacy_root/"library.sqlite3")
    db.execute("CREATE TABLE sounds(owner TEXT PRIMARY KEY,filename TEXT,description TEXT,loop INTEGER)")
    db.execute("INSERT INTO sounds VALUES(?,?,?,?)",(owner_key(a),legacy_name,"旧雨声",1));db.commit();db.close()
    migrated=SoundLibrary(legacy_root);lease=migrated.last(owner_key(a))
    assert lease and lease.path.name==legacy_name;lease.cleanup()
    extra=migrated.save(owner_key(a),"沙沙声",raw,True);extra.cleanup()
    assert migrated.list(owner_key(a))["total"]==2 and (legacy_audio/legacy_name).exists()
    same=migrated.save(owner_key(a),"沙沙声",raw,True);same.cleanup()
    assert migrated.list(owner_key(a))["total"]==3
    for number in range(22):
        item=migrated.save(owner_key(a),"声音"+str(number),raw,True);item.cleanup()
    page1=migrated.list(owner_key(a));page2=migrated.list(owner_key(a),page1["next_offset"])
    assert len(page1["sounds"])==20 and len(page2["sounds"])==5 and page2["next_offset"] is None
    assert not ({x["sound_id"] for x in page1["sounds"]}&{x["sound_id"] for x in page2["sounds"]})
    migrated.close()
    print("PASS descriptive names, device isolation, retained leases, cross-process reuse, actual FFmpeg timed/indefinite loops, cancellation, MCP download and free replay")
asyncio.run(main())
