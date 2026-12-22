import ast,subprocess,tempfile,threading,time,sys
from pathlib import Path
from types import SimpleNamespace as Obj
source=Path(__file__).resolve().parents[2]/"core/utils/util.py"
fn=next(n for n in ast.parse(source.read_text(encoding="utf-8")).body if isinstance(n,ast.FunctionDef) and n.name=="_audio_to_data_stream_inner")
children=[];commands=[];real_popen=subprocess.Popen

def stalled(*args,**kwargs):
    commands.append(args[0])
    process=real_popen([sys.executable,"-c","import time;time.sleep(30)"],**kwargs)
    children.append(process);return process
scope=dict(subprocess=Obj(Popen=stalled,DEVNULL=subprocess.DEVNULL,PIPE=subprocess.PIPE,TimeoutExpired=subprocess.TimeoutExpired),tempfile=tempfile,threading=threading,AudioSegment=Obj(converter="ffmpeg"),pcm_to_data_stream=lambda *a:None)
exec(compile(ast.fix_missing_locations(ast.Module(body=[fn],type_ignores=[])),str(source),"exec"),scope)
cancel=threading.Event()
def callback(*args):pass
callback.cancelled=cancel.is_set
for url in ["https://evil.example/a.mp3","https://user:password@cdn.audiolib.ai/a.mp3"]:
    try:scope["_audio_to_data_stream_inner"](url,False,callback,16000,None)
    except ValueError:pass
    else:raise AssertionError("Unsafe remote source accepted")
assert not children
timer=threading.Timer(.2,cancel.set);timer.start();started=time.monotonic()
try:
    scope["_audio_to_data_stream_inner"]("https://cdn.audiolib.ai/test.mp3",False,callback,16000,None)
    raise AssertionError("Read did not cancel")
except InterruptedError:
    assert time.monotonic()-started<2 and all(p.poll() is not None for p in children)
finally:timer.cancel()
assert "-rw_timeout" in commands[0] and "-http_proxy" in commands[0]
assert commands[0][commands[0].index("-http_proxy")+1]==""
scope["subprocess"]=subprocess
scope["pcm_to_data_stream"]=lambda pcm,opus,callback,*_:callback(pcm)
with tempfile.TemporaryDirectory() as folder:
    path=Path(folder)/"fixture.mp3"
    subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i","sine=frequency=440:duration=2",str(path)],check=True)
    frames=[]
    def first(data):
        frames.append(len(data))
        if len(frames)==5:raise InterruptedError("test stop")
    try:scope["_audio_to_data_stream_inner"](str(path),False,first,16000,None)
    except InterruptedError:pass
    assert frames==[1920]*5
print("PASS source validation, stalled-network cancellation/child exit, no proxy, actual FFmpeg incremental frames")
