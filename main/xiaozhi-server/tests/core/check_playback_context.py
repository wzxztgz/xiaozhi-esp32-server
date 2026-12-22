"""Actual-send tracking and request-context integration, without paid model calls."""
import ast,asyncio,hashlib,json,sys,threading,time
from collections import deque
from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import AsyncMock,Mock
from typing import List,Dict
root=Path(__file__).resolve().parents[2];sys.path.insert(0,str(root))
from core.utils.playback_context import MediaPacket,media_marker,mark_started,mark_state,with_playback_context

def extract(path,name,namespace,nested=False):
    tree=ast.parse(path.read_text(encoding="utf-8"))
    node=next(n for n in ast.walk(tree) if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)) and n.name==name)
    exec(compile(ast.fix_missing_locations(ast.Module(body=[node],type_ignores=[])),str(path),"exec"),namespace)
    return namespace[name]

async def main():
    conn=Obj(sentence_id="turn",tts_epoch=0,client_abort=False,stop_event=threading.Event(),device_id="device",
             websocket=Obj(send=AsyncMock()),conn_from_mqtt_gateway=False)
    ambient=media_marker(conn,"ambient","雨声","sound-id","generate_sound_effect","saved_item")
    song=media_marker(conn,"music","歌曲A","歌曲A","play_music","restart_track")
    ns=dict(time=time,performance_trace_enabled=lambda _:False,log_perf=Mock(),AUDIO_FRAME_DURATION=60)
    send=extract(root/"core/handle/sendAudioHandle.py","_do_send_audio",ns)
    flow={"packet_count":0,"sequence":0,"sentence_id":"turn"}
    packet=MediaPacket(b"music-frame",song)
    assert not hasattr(conn,"recent_playback") # merely preparing/enqueuing is not playback
    await send(conn,b"spoken-introduction",flow)
    assert not hasattr(conn,"recent_playback")
    conn.websocket.send=AsyncMock(side_effect=OSError("offline"))
    try:await send(conn,packet,flow)
    except OSError:pass
    else:raise AssertionError("Expected a send failure")
    assert not hasattr(conn,"recent_playback")
    conn.websocket.send=AsyncMock()
    await send(conn,packet,flow)
    assert conn.recent_playback["kind"]=="music"
    mark_state(conn,"stopped")
    assert conn.recent_playback["state"]=="stopped"
    mark_state(conn,"ended")
    assert conn.recent_playback["state"]=="stopped" # late stop notification cannot overwrite interrupt
    history=[{"role":"system","content":"original"},{"role":"user","content":"继续放"}]
    snapshot=with_playback_context(conn,history)
    assert history[0]["content"]=="original"
    assert '"kind": "music"' in snapshot[0]["content"] and "不能默认调用音效库" in snapshot[0]["content"]
    assert with_playback_context(conn,history)==snapshot # no accumulated context copies
    # The actual intent-cache implementation varies its key with playback context.
    keys=[]
    class Capture(Exception):pass
    def get_cache(*args):keys.append(args[-1]);raise Capture()
    provider=Obj(llm=Obj(model_name="test"),cache_manager=Obj(get=get_cache),CacheType=Obj(INTENT="intent"))
    conn.func_handler=Obj()
    detect=extract(root/"core/providers/intent/intent_llm/intent_llm.py","detect_intent",
                   dict(List=List,Dict=Dict,time=time,hashlib=hashlib,logger=Mock(),TAG="test"))
    for marker in [song,ambient]:
        mark_started(conn,marker)
        try:await detect(provider,conn,[],"继续放")
        except Capture:pass
    assert len(keys)==2 and keys[0]!=keys[1]
    # Actual function-call request closure receives the same transient state.
    captured=[]
    llm=Obj(response_with_functions=lambda sid,history,**kw:captured.append(history))
    fake=Obj(dialogue=Obj(get_llm_dialogue_with_memory=lambda *a,**kw:history),config={},intent_type="function_call",llm=llm,session_id="session",recent_playback=conn.recent_playback)
    closure=extract(root/"core/connection.py","_start_llm_stream",
                    dict(self=fake,memory_str=None,speaker_for_system=None,common_prompt="",functions=[]))
    closure();assert '"kind": "ambient"' in captured[0][0]["content"]
    # Metadata travels unchanged through the actual rate-control queue.
    cls=extract(root/"core/utils/audioRateController.py","AudioRateController",
                dict(time=time,asyncio=asyncio,deque=deque,logger=Mock(),TAG="test"))
    rate=cls(60)
    before=[]
    async def dispatch(data):
        before.append(conn.recent_playback["kind"])
        await send(conn,data,flow)
    rate.add_audio(b"prior-audio");rate.add_audio(packet)
    await rate.check_queue(dispatch)
    assert before==["ambient","ambient"] and conn.recent_playback["kind"]=="music"
    # Stale marked packets never send and never overwrite newer media.
    old_count=conn.websocket.send.await_count
    conn.tts_epoch+=1
    await send(conn,MediaPacket(b"old",ambient),flow)
    assert conn.websocket.send.await_count==old_count and conn.recent_playback["kind"]=="music"
    print("PASS actual-send-only tracking, failure/stale rejection, interrupt state, rate queue, function_call context, intent cache separation; no model API calls")
asyncio.run(main())
