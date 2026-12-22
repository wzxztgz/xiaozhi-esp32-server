"""Persistent reuse, cancellation and real FFmpeg looping without paid API calls."""
import ast, asyncio, json, os, subprocess, sys, tempfile, threading, time
from pathlib import Path
from queue import Queue
from types import SimpleNamespace as Obj
from unittest.mock import patch, AsyncMock
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))
with patch("config.logger.setup_logging"):
    from core.providers.tools import sound_effect as effect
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

if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        path=Path(directory)/"sound.mp3"
        subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=0.18",str(path)],check=True)
        check_stream(path)
    print("PASS timed/indefinite local loop, MP3 sample-based duration and cancellation")
