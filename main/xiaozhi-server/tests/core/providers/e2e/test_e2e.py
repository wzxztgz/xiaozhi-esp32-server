"""端到端探索模式：签名、事件归一、工具回注、hello 路由、本地假上游。"""

import asyncio
import base64
import json
import shutil
import subprocess
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))


def _tone(freq, ms, amp, rate=16000):
    import numpy as np

    count = int(rate * ms / 1000)
    timeline = np.arange(count, dtype=np.float32) / rate
    wave = np.sin(2 * np.pi * freq * timeline) * amp
    return wave.astype(np.int16).tobytes()


def _allow_import_without_libopus():
    try:
        import opuslib_next  # noqa: F401
    except Exception:
        module = types.ModuleType("opuslib_next")
        constants = types.ModuleType("opuslib_next.constants")
        constants.APPLICATION_AUDIO = 0
        constants.SIGNAL_VOICE = 0

        class _Encoder:
            def __init__(self, *args, **kwargs):
                pass

        module.Encoder = _Encoder
        module.constants = constants
        sys.modules["opuslib_next"] = module
        sys.modules["opuslib_next.constants"] = constants


_allow_import_without_libopus()

if __name__ == "__main__":
    # 直接运行时没有 pytest conftest。挡掉 manager-api，并避开沙箱里会总线错误的 numpy。
    if "numpy" not in sys.modules:
        _numpy = types.ModuleType("numpy")
        _numpy.ndarray = type("ndarray", (), {})
        _numpy.int16 = "int16"
        _numpy.float32 = "float32"
        sys.modules["numpy"] = _numpy

    import yaml
    import config.config_loader as _config_loader
    import config.manage_api_client as _manage_api

    _root = Path(__file__).resolve().parents[4]
    _config = yaml.safe_load((_root / "config.yaml").read_text(encoding="utf-8")) or {}
    _custom_path = _root / "data" / ".config.yaml"
    if _custom_path.exists():
        _custom = yaml.safe_load(_custom_path.read_text(encoding="utf-8")) or {}
        _custom.pop("manager-api", None)
        _config = _config_loader.merge_configs(_config, _custom)

    async def _load_config_for_tests(*_args, **_kwargs):
        return _config

    _config_loader.load_config = _load_config_for_tests
    _manage_api.init_service = lambda *_args, **_kwargs: None
    _manage_api.get_server_config = _load_config_for_tests

from plugins_func.register import Action, ActionResponse
from core.providers.e2e.doubao import DoubaoSession
from core.providers.e2e.events import (
    AssistantTranscript,
    AudioDelta,
    ResponseFinished,
    ResponseStarted,
    ToolCall,
    UserTranscript,
    parse_upstream,
)
from core.providers.e2e.factory import create_session
from core.providers.e2e.qwen import QwenSession
from core.providers.e2e.tencent import TencentSession
from core.providers.e2e.tools import (
    merge_provider_block,
    model_or_voice,
    needs_spoken_rewrite,
    silence_pcm,
    should_enter,
    spoken_tool_text,
    split_tools,
    tool_output_text,
)
from core.providers.e2e.tc3 import build_ete_url


OPENAI_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "direct_answer",
            "description": "直接回答",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_weather",
            "description": "查询天气",
            "parameters": {
                "type": "object",
                "properties": {"location": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": "联网搜索",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
            },
        },
    },
]


def test_tc3_matches_demo_algorithm():
    node = shutil.which("node")
    assert node, "需要 node 来对照 demo 的签名算法"
    script = r"""
const crypto = require("crypto");
const hmac = (key, msg) => crypto.createHmac("sha256", key).update(msg).digest();
const sha256hex = (s) => crypto.createHash("sha256").update(s).digest("hex");
const appId = "1300000000";
const secretId = "AKIDexample";
const secretKey = "secret-key";
const host = "mps.cloud.tencent.com";
const model = "audio-s-realtime-3.0";
const timeoutSec = 60;
const now = 1730000000;
const nonce = "123456789";
const pathPart = `/ete/v1/${appId}`;
const params = {
  model,
  secretId,
  timeStamp: String(now),
  expired: String(now + 600),
  nonce: String(nonce),
  timeoutSec: String(timeoutSec),
};
const canonicalQS = Object.keys(params).sort().map((k) => `${k}=${encodeURIComponent(params[k])}`).join("&");
const canonicalRequest = [
  "post", pathPart, canonicalQS,
  "content-type:application/json; charset=utf-8",
  `host:${host}`, "", "content-type;host", "",
].join("\n");
const date = new Date(now * 1000).toISOString().slice(0, 10);
const credentialScope = `${date}/mps/tc3_request`;
const stringToSign = ["TC3-HMAC-SHA256", String(now), credentialScope, sha256hex(canonicalRequest)].join("\n");
const kDate = hmac("TC3" + secretKey, date);
const kService = hmac(kDate, "mps");
const kSigning = hmac(kService, "tc3_request");
const signature = crypto.createHmac("sha256", kSigning).update(stringToSign).digest("hex");
process.stdout.write(`wss://${host}${pathPart}?${canonicalQS}&signature=${signature}`);
"""
    expected = subprocess.check_output([node, "-e", script], text=True)
    actual = build_ete_url(
        app_id="1300000000",
        secret_id="AKIDexample",
        secret_key="secret-key",
        host="mps.cloud.tencent.com",
        model="audio-s-realtime-3.0",
        timeout_sec=60,
        now=1730000000,
        nonce="123456789",
    )
    assert actual == expected


def test_split_tools_lets_weather_query_the_default_city():
    tools = [
        {
            "type": "function",
            "function": {
                "name": "get_weather",
                "description": (
                    "获取某个地点的天气。"
                    "重要：本地未来7天天气已在上下文中提供，用户未指明其他城市时绝对不要调用此工具。"
                ),
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    flat, nested = split_tools(tools)
    assert "不要调用" not in flat[0]["description"]
    assert "留空" in flat[0]["description"]
    assert nested[0]["function"]["description"] == flat[0]["description"]


def test_split_tools_drops_direct_answer_and_keeps_both_shapes():
    flat, nested = split_tools(OPENAI_TOOLS)
    names = [item["name"] for item in flat]
    assert names == ["get_weather", "web_search"]
    assert nested[0]["function"]["name"] == "get_weather"
    assert "direct_answer" not in names
    assert "不要调用" in flat[1]["description"]
    assert flat[1]["description"].count("不要调用") == 1


def test_structured_tool_text_needs_a_spoken_rewrite():
    raw = "【联网搜索结果】\n1. 标题：发布会\n   摘要：今天发布"
    assert needs_spoken_rewrite("web_search", raw, ActionResponse(Action.REQLLM, raw, None))
    assert needs_spoken_rewrite("lookup_order", '{"items":[1]}', ActionResponse(Action.REQLLM, "{}", None), mcp=True)
    assert not needs_spoken_rewrite("get_weather", "北京晴", ActionResponse(Action.REQLLM, "北京晴", None))
    assert not needs_spoken_rewrite("play_music", "正在播放", ActionResponse(Action.RESPONSE, None, "正在播放"))


def test_spoken_tool_text_reads_the_headline_not_the_prompt():
    raw = (
        "根据下列数据，用zh_CN回应用户的新闻查询请求：\n\n"
        "新闻标题: 今天上午有发布会\n"
        "(请以自然、流畅的方式向用户播报这条新闻标题，提示用户可以要求获取详细内容。)"
    )
    assert spoken_tool_text(raw) == "今天上午有发布会。想听详细内容可以跟我说。"
    assert spoken_tool_text("北京晴") == "北京晴"
    assert spoken_tool_text("") == "没有查到结果"


def test_tool_output_text_by_action():
    assert tool_output_text(ActionResponse(Action.REQLLM, "北京晴", None)) == "北京晴"
    assert tool_output_text(ActionResponse(Action.RESPONSE, None, "正在播放")) == "正在播放"
    assert tool_output_text(ActionResponse(Action.ERROR, None, "失败")) == "失败"


def test_console_voice_overrides_local_and_blank_secret_stays():
    merged = merge_provider_block(
        {
            "appid": "local-app",
            "secret_id": "sid",
            "secret_key": "skey",
            "models": {"female": "old-female", "male": "old-male"},
        },
        {
            "appid": "",
            "secret_key": "",
            "host": "mps.cloud.tencent.com",
            "models": {"female": "audio-s-realtime-3.0"},
        },
    )
    assert merged["appid"] == "local-app"
    assert merged["secret_id"] == "sid"
    assert merged["secret_key"] == "skey"
    assert merged["host"] == "mps.cloud.tencent.com"
    assert merged["models"]["female"] == "audio-s-realtime-3.0"
    assert merged["models"]["male"] == "old-male"
    config = {
        "tencent_ete": {
            "appid": "a",
            "secret_id": "b",
            "secret_key": "c",
            "female_model": "audio-s-realtime-3.0",
            "male_model": "audio-gg-3.8-live",
        }
    }
    assert model_or_voice(config, "tencent", "male") == "audio-gg-3.8-live"


def test_should_enter_requires_voice_and_provider():
    assert should_enter("female", "tencent")
    assert should_enter("male", "qwen")
    assert not should_enter(None, "tencent")
    assert not should_enter("", "doubao")
    assert not should_enter("robot", "tencent")
    assert not should_enter("female", "")
    assert not should_enter("female", "openai")


def test_session_fields_and_tool_result_shape():
    tools_flat, tools_nested = split_tools(OPENAI_TOOLS)
    tencent = TencentSession(
        {"url": "ws://127.0.0.1/unused", "vad_silence_ms": 600},
        "audio-s-realtime-3.0",
        "你是助手",
        tools_flat,
        lambda event: None,
    )
    start = tencent.start_messages()[0]["session"]
    assert start["tools"][0]["name"] == "get_weather"
    assert "voice" not in start["audio"]["output"]
    assert "speed" not in json.dumps(start)
    silence = tencent.listen_stop_messages()[0]["audio"]
    assert base64.b64decode(silence) == silence_pcm(600)
    tencent_tool = tencent.tool_result_messages("c1", "北京晴")[0]
    assert tencent_tool["item"]["type"] == "function_call_output"

    doubao = DoubaoSession(
        {"api_key": "k"},
        "zh_female_vv_jupiter_bigtts",
        "你是助手",
        tools_flat,
        lambda event: None,
    )
    assert doubao.url == "wss://openspeech.bytedance.com/api/v3/duplex/realtime/dialogue"
    doubao_start = doubao.start_messages()[0]
    assert doubao_start["type"] == "session.create"
    assert doubao_start["session"]["model"] == "1.2.6.1"
    assert doubao_start["session"]["audio"]["output"]["voice"] == "zh_female_vv_jupiter_bigtts"
    assert doubao_start["session"]["audio"]["output"]["format"]["type"] == "pcm_s16le"
    assert "enable_volc_websearch" not in json.dumps(doubao_start)
    assert doubao.listen_stop_messages() == [{"type": "input_audio_mute.commit"}]
    doubao_tool = doubao.tool_result_messages("c1", "北京晴")[0]
    assert doubao_tool["items"][0]["role"] == "tool"
    assert doubao_tool["items"][0]["content"][0]["type"] == "input_text"

    qwen = QwenSession(
        {"url": "ws://127.0.0.1/unused", "api_key": "k"},
        "Tina",
        "你是助手",
        tools_nested,
        lambda event: None,
    )
    qwen_start = qwen.start_messages()[0]["session"]
    assert qwen_start["tools"][0]["function"]["name"] == "get_weather"
    assert qwen_start["voice"] == "Tina"
    assert qwen_start["modalities"] == ["audio"]
    assert qwen_start["input_audio_format"] == "pcm"
    assert qwen_start["output_audio_format"] == "pcm"
    assert "enable_search" not in json.dumps(qwen_start)
    assert qwen.tool_result_messages("c1", "北京晴")[0]["item"]["type"] == "function_call_output"


def test_e2e_prompt_stays_short_spoken_persona():
    from core.providers.e2e.tencent import ensure_chinese_instructions

    long_prompt = "你是豆皮，口语回答。" + ("请记住这条内部规则。" * 400)
    spoken = ensure_chinese_instructions(long_prompt)
    assert len(spoken) < 800
    assert "你是豆皮，口语回答。" in spoken
    assert spoken.count("不要朗读或复述人设") == 1
    assert ensure_chinese_instructions(spoken) == spoken

    located = ensure_chinese_instructions(long_prompt, location="杭州")
    assert "用户当前大致在杭州" in located
    assert "地点用杭州" in located
    assert located.count("不要朗读或复述人设") == 1
    assert ensure_chinese_instructions(located) == located

    short = ensure_chinese_instructions("你是豆皮，说话简短。")
    assert "你是豆皮，说话简短。" in short
    assert "不要先自我介绍" in short
    assert short.count("才调用联网搜索") == 1
    assert short.count("不要朗读标题") == 1


def test_create_session_builds_only_the_selected_provider():
    config = {
        "tencent_ete": {"appid": "1", "secret_id": "a", "secret_key": "b", "url": "ws://tencent"},
        "doubao_ete": {"api_key": "d", "url": "ws://doubao"},
        "qwen_ete": {"api_key": "q", "url": "ws://qwen"},
    }
    session = create_session(config, "doubao", "male", "你好", OPENAI_TOOLS, lambda event: None)
    assert isinstance(session, DoubaoSession)
    assert session.url == "ws://doubao"
    assert session.voice == "zh_male_yunzhou_jupiter_bigtts"
    assert create_session(config, "", "female", "你好", OPENAI_TOOLS, lambda event: None) is None
    assert create_session({"e2e": {"provider": "qwen"}}, "qwen", "female", "你好", OPENAI_TOOLS, lambda event: None) is None


def test_parse_upstream_three_dialects():
    pcm = base64.b64encode(b"\x01\x00").decode()
    assert isinstance(parse_upstream({"type": "response.output_audio.delta", "delta": pcm})[0], AudioDelta)
    qwen_audio = parse_upstream({"type": "response.audio.delta", "delta": pcm})[0]
    assert isinstance(qwen_audio, AudioDelta) and qwen_audio.pcm == b"\x01\x00"
    assert isinstance(
        parse_upstream({"type": "response.audio_transcript.done", "transcript": "你好"})[0],
        AssistantTranscript,
    )
    assert isinstance(parse_upstream({"type": "response.created"})[0], ResponseStarted)
    assert isinstance(parse_upstream({"type": "response.output_audio.started"})[0], ResponseStarted)
    done = parse_upstream({"type": "response.done", "response": {"status": "cancelled"}})[0]
    assert isinstance(done, ResponseFinished) and done.cancelled
    user = parse_upstream(
        {"type": "conversation.item.input_audio_transcription.completed", "transcript": "天气"}
    )[0]
    assert isinstance(user, UserTranscript) and user.final and user.text == "天气"
    calls = parse_upstream(
        {
            "type": "response.function_call_arguments.done",
            "items": [{"call_id": "c9", "name": "web_search", "arguments": "{}"}],
        }
    )
    assert calls == [ToolCall("c9", "web_search", "{}")]
    assert parse_upstream({"type": "session.updated"}) == []


class _Logger:
    def bind(self, **kwargs):
        return self

    def debug(self, *args, **kwargs):
        pass

    def info(self, *args, **kwargs):
        pass

    def warning(self, *args, **kwargs):
        pass

    def error(self, *args, **kwargs):
        pass


class _WebSocket:
    def __init__(self):
        self.sent = []

    async def send(self, payload):
        self.sent.append(payload)


class _Handler:
    finish_init = True

    def __init__(self):
        self.calls = []
        self.tool_manager = self

    def refresh_tools(self):
        pass

    def get_functions(self):
        return OPENAI_TOOLS

    async def handle_llm_function_call(self, conn, data):
        self.calls.append(data["name"])
        if data["name"] == "get_weather":
            return ActionResponse(Action.REQLLM, "北京晴", None)
        if data["name"] == "web_search":
            return ActionResponse(Action.REQLLM, "搜索结果", None)
        return ActionResponse(Action.ERROR, None, "未知工具")


def _conn(provider, url):
    conn = type("Conn", (), {})()
    conn.logger = _Logger()
    conn.websocket = _WebSocket()
    conn.welcome_msg = {"type": "hello", "audio_params": {"sample_rate": 16000}}
    conn.session_id = "s1"
    conn.prompt = "你是助手"
    conn.features = {}
    conn.ete_voice = None
    conn.ete_active = False
    conn.ete_failed = False
    conn.e2e_bridge = None
    conn.client_is_speaking = False
    conn.client_aec = False
    conn.close_after_chat = False
    conn.func_handler = _Handler()
    conn.config = {
        "e2e": {"provider": provider},
        "prompt": "你是助手",
        "tencent_ete": {
            "appid": "1",
            "secret_id": "a",
            "secret_key": "b",
            "url": url if provider == "tencent" else "ws://127.0.0.1:1",
        },
        "doubao_ete": {
            "api_key": "d",
            "url": url if provider == "doubao" else "ws://127.0.0.1:1",
            "model": "1.2.6.1",
        },
        "qwen_ete": {
            "api_key": "q",
            "url": url if provider == "qwen" else "ws://127.0.0.1:1",
            "model": "qwen3.8-omni-flash-realtime",
        },
    }
    return conn


def test_hello_routes_only_when_voice_and_provider_are_set():
    from core.handle.helloHandle import handleHelloMessage

    async def scenario():
        missing = _conn("", "ws://127.0.0.1:1")
        await handleHelloMessage(missing, {"type": "hello", "audio_params": {"format": "opus", "sample_rate": 16000}})
        assert missing.ete_voice is None
        assert missing.welcome_msg["audio_params"]["sample_rate"] == 16000

        illegal = _conn("tencent", "ws://127.0.0.1:1")
        await handleHelloMessage(
            illegal,
            {"type": "hello", "features": {"ete": "robot"}, "audio_params": {"sample_rate": 16000}},
        )
        assert illegal.ete_voice is None

        selected = _conn("", "ws://127.0.0.1:1")
        await handleHelloMessage(selected, {"type": "hello", "features": {"ete": "female"}})
        assert selected.ete_voice == "female"
        assert selected.welcome_msg["audio_params"]["sample_rate"] == 24000
        await asyncio.sleep(0.05)
        assert selected.ete_active is False

        closed = _conn("", "ws://127.0.0.1:1")
        closed.ete_voice = "male"
        from core.providers.e2e.bridge import E2EBridge

        bridge = E2EBridge(closed)
        await bridge.ensure_started()
        assert closed.ete_active is False

        activating = _conn("tencent", "ws://127.0.0.1:9")
        activating.ete_voice = "female"
        activating.voice_activation_handler = object()
        await E2EBridge(activating).ensure_started()
        assert activating.ete_active is False
        assert activating.ete_failed is False

    asyncio.run(scenario())


class _RecordingEncoder:
    """记下桥准备下发的 PCM，并吐出一个假 Opus 帧。本机没有 libopus 时仍能验证下行。"""

    def __init__(self, sample_rate, channels, frame_ms):
        self.sample_rate = sample_rate
        self.channels = channels
        self.frame_ms = frame_ms
        self.pcm = bytearray()

    def encode_pcm_to_opus_stream(self, pcm_data, end_of_stream, callback):
        if pcm_data:
            self.pcm.extend(pcm_data)
            callback(b"opus-frame")

    def reset_state(self):
        pass


def test_tool_ack_only_when_the_call_is_slow():
    from core.providers.e2e.bridge import E2EBridge

    class _ClockSession:
        def __init__(self):
            self.spoken = []
            self.results = []

        def wants_response_followup(self):
            return True

        async def speak_now(self, text, limit=120):
            self.spoken.append(text)

        async def submit_tool_result(self, call_id, text):
            self.results.append((call_id, text))

        async def cancel(self):
            return None

    class _PausingHandler(_Handler):
        def __init__(self, delay):
            super().__init__()
            self.delay = delay

        async def handle_llm_function_call(self, conn, data):
            await asyncio.sleep(self.delay)
            return await super().handle_llm_function_call(conn, data)

    async def scenario():
        conn = _conn("tencent", "ws://127.0.0.1:1")
        session = _ClockSession()
        bridge = E2EBridge(conn)
        bridge.session = session
        bridge._TOOL_ACK_AFTER = 0.05

        conn.func_handler = _PausingHandler(0)
        await bridge._on_tool_call(ToolCall("c1", "get_weather", "{}"))
        await asyncio.sleep(0.08)
        assert session.spoken == []
        assert session.results == [("c1", "北京晴")]

        conn.func_handler = _PausingHandler(0.12)
        await bridge._on_tool_call(ToolCall("c2", "web_search", "{}"))
        assert session.spoken == ["请稍等，我查一下。"]
        assert session.results == [("c1", "北京晴")]
        bridge._turn_open = False
        await bridge._speak_pending_tool()
        assert session.results == [("c1", "北京晴")]
        bridge._tool_ack_open = False
        await bridge._speak_pending_tool()
        assert session.results == [("c1", "北京晴")]
        assert session.spoken == ["请稍等，我查一下。", "搜索结果"]

    asyncio.run(scenario())


def test_abort_drops_leftover_audio_and_reopens_the_mic():
    from core.providers.e2e.bridge import E2EBridge

    class _MuteSession:
        def __init__(self):
            self.muted = True
            self.cancelled = 0
            self.sent = []

        async def set_playback(self, playing):
            self.muted = playing

        async def cancel(self):
            self.cancelled += 1

        async def send_pcm(self, pcm):
            self.sent.append(pcm)

    async def scenario():
        conn = _conn("tencent", "ws://127.0.0.1:1")
        conn.ete_active = True
        conn.client_abort = False
        conn.client_listen_mode = "auto"
        conn.tts_epoch = 0
        conn.tts = None
        conn.clear_queues = lambda: None
        conn.clearSpeakStatus = lambda: setattr(conn, "client_is_speaking", False)
        session = _MuteSession()
        bridge = E2EBridge(conn)
        conn.e2e_bridge = bridge
        bridge.session = session
        bridge._turn_open = True
        conn.client_is_speaking = True

        await bridge.on_device_abort()
        assert session.cancelled == 1
        assert session.muted is False
        await bridge._on_audio(AudioDelta(b"\x01\x00" * 100))
        assert bridge._turn_open is False
        assert conn.client_is_speaking is False
        assert bridge._drop_downlink is True

        from core.providers.e2e.events import ResponseStarted

        await bridge._on_audio(ResponseStarted())
        assert bridge._drop_downlink is False
        assert bridge._turn_open is True
        assert conn.client_abort is False
        bridge._barge.warmup_ms = 0
        bridge._barge.warmup_left = 0
        quiet = _tone(300, 60, 180)
        for _ in range(12):
            await bridge.feed_pcm(quiet)
        assert session.cancelled == 1
        assert session.sent == []
        speech = _tone(300, 60, 8000)
        for _ in range(9):
            await bridge.feed_pcm(speech)
            assert session.cancelled == 1
        for _ in range(8):
            await bridge.feed_pcm(quiet)
        assert session.cancelled == 2
        assert speech in session.sent
        assert conn.client_abort is True

    asyncio.run(scenario())


def test_barge_gate_rejects_echo_noise_and_short_bursts():
    from core.providers.e2e.barge import BargeGate

    gate = BargeGate()
    gate.warmup_ms = 0

    gate.begin_playback()
    gate.warmup_left = 0
    for _ in range(12):
        assert gate.feed(_tone(180, 60, 180)) is None
    assert gate.armed is False

    gate.begin_playback()
    gate.warmup_left = 0
    for _ in range(4):
        assert gate.feed(_tone(300, 60, 8000)) is None
    for _ in range(8):
        assert gate.feed(_tone(180, 60, 180)) is None
    assert gate.armed is False

    gate.begin_playback()
    gate.warmup_left = 0
    played = _tone(440, 60, 7000)
    for _ in range(10):
        gate.note_playback(played)
    for _ in range(16):
        assert gate.feed(played) is None
    assert gate.armed is False

    heard = None
    for _ in range(10):
        heard = gate.feed(_tone(900, 60, 8000))
    assert heard is None
    for _ in range(8):
        heard = gate.feed(_tone(180, 60, 180))
        if heard:
            break
    assert heard
    assert played not in heard
    assert _tone(900, 60, 8000) in heard


def test_structured_search_is_rewritten_before_it_is_spoken():
    from core.providers.e2e.bridge import E2EBridge

    raw = "【联网搜索结果】\n1. 标题：发布会\n   摘要：今天上午发布"

    class _Rewriter:
        def response_no_stream(self, system, user):
            assert "发布会" in user
            return "今天上午有一场发布会。"

    class _SearchHandler(_Handler):
        async def handle_llm_function_call(self, conn, data):
            return ActionResponse(Action.REQLLM, raw, None)

    async def scenario():
        conn = _conn("tencent", "ws://127.0.0.1:1")
        conn.llm = _Rewriter()
        conn.func_handler = _SearchHandler()
        session = type("Session", (), {"results": []})()

        def wants_response_followup():
            return False

        async def submit_tool_result(call_id, text):
            session.results.append((call_id, text))

        session.wants_response_followup = wants_response_followup
        session.submit_tool_result = submit_tool_result
        bridge = E2EBridge(conn)
        bridge.session = session
        bridge._last_user_text = "今天有什么新闻"
        await bridge._on_tool_call(ToolCall("c1", "web_search", "{}"))
        assert session.results == [("c1", raw)]

    asyncio.run(scenario())


def test_user_transcript_does_not_start_tts():
    async def scenario():
        conn = _conn("tencent", "ws://127.0.0.1:1")
        conn.dialogue = type("Dialogue", (), {"items": [], "put": lambda self, message: self.items.append(message)})()
        from core.providers.e2e.bridge import E2EBridge

        bridge = E2EBridge(conn)
        await bridge._on_user_transcript(UserTranscript("今天天气怎么样", True))
        sent = [json.loads(item) for item in conn.websocket.sent]
        assert sent == [{"type": "stt", "text": "今天天气怎么样", "session_id": "s1"}]
        assert conn.client_is_speaking is False
        assert conn.dialogue.items[0].role == "user"

    asyncio.run(scenario())


def test_voice_message_confirmation_handles_final_transcript_locally(monkeypatch):
    from unittest.mock import AsyncMock
    from core.providers.e2e.bridge import E2EBridge
    import plugins_func.functions.send_voice_message as voice_message

    async def scenario():
        conn = _conn("tencent", "ws://127.0.0.1:1")
        conn.device_id = "02:00:00:00:00:01"
        bridge = E2EBridge(conn)
        bridge._stop_upstream_reply = AsyncMock()
        post = AsyncMock(side_effect=[
            {"code": "CONFIRM_REQUIRED", "data": {
                "senderAccountId": "10", "resolved": {},
                "choices": {"小蓝": [
                    {"accountId": "20", "nickname": "小蓝", "phoneSuffix": "0123"},
                    {"accountId": "30", "nickname": "小兰", "phoneSuffix": "4567"},
                ]},
            }},
            {"code": "OK", "data": {"upload": {}}},
        ])
        monkeypatch.setattr(voice_message, "post_manager_voice_msg_api", post)
        monkeypatch.setattr(voice_message, "speak_direct_text", AsyncMock())
        await voice_message.send_voice_message(conn, ["小蓝"])
        await bridge._on_user_transcript(UserTranscript("尾号零幺二三", False))
        assert post.await_count == 1
        await bridge._on_user_transcript(UserTranscript("尾号零幺二三", True))
        bridge._stop_upstream_reply.assert_awaited_once()
        assert post.await_args.args[2]["selectedAccounts"] == {"小蓝": "20"}
        assert [json.loads(frame)["action"] for frame in conn.websocket.sent] == ["upload_auth"]

    asyncio.run(scenario())


def test_e2e_rebind_and_unbind_take_over_locally():
    import core.handle.voice_activation as voice

    calls = []

    async def fake_unbind(conn):
        calls.append(("unbind",))
        conn.voice_activation_handler = object()

    async def fake_skills(conn, announce=None, rebind=False, services=None):
        calls.append(("skills", announce, rebind, tuple(services or [])))
        conn.voice_activation_handler = object()

    original_unbind = voice.start_unbind
    original_skills = voice.start_skills_onboarding
    voice.start_unbind = fake_unbind
    voice.start_skills_onboarding = fake_skills

    class _Session:
        def __init__(self):
            self.cancelled = 0

        async def set_playback(self, playing):
            return None

        async def cancel(self):
            self.cancelled += 1

        async def listen_stop(self):
            self.listen_stops = getattr(self, "listen_stops", 0) + 1

    async def scenario():
        from core.providers.e2e.bridge import E2EBridge

        conn = _conn("tencent", "ws://127.0.0.1:1")
        conn.dialogue = type(
            "Dialogue", (), {"items": [], "put": lambda self, message: self.items.append(message)}
        )()
        conn.clear_queues = lambda: None
        conn.clearSpeakStatus = lambda: setattr(conn, "client_is_speaking", False)
        conn.tts_epoch = 0
        session = _Session()
        bridge = E2EBridge(conn)
        bridge.session = session

        await bridge._on_user_transcript(UserTranscript("帮我重新绑定", True))
        assert calls == [("skills", "好的，重新绑定授权技能。", True, ())]
        assert session.cancelled == 1
        sent = [json.loads(item) for item in conn.websocket.sent]
        assert sent == [
            {"type": "stt", "text": "帮我重新绑定", "session_id": "s1"},
            {"type": "tts", "state": "stop", "session_id": "s1"},
        ]
        assert conn.client_is_speaking is False

        before = len(conn.websocket.sent)
        await bridge._on_audio(ResponseStarted())
        await bridge._on_audio(AudioDelta(b"\x01\x00" * 40))
        assert len(conn.websocket.sent) == before
        assert bridge._drop_downlink is True

        from core.handle.textHandler.listenMessageHandler import ListenTextMessageHandler
        from core.providers.asr.dto.dto import InterfaceType

        conn.asr = type("ASR", (), {"interface_type": InterfaceType.STREAM})()
        conn.client_listen_mode = "auto"
        conn.ete_active = True
        conn.e2e_bridge = bridge
        await ListenTextMessageHandler().handle(conn, {"state": "stop"})
        assert getattr(session, "listen_stops", 0) == 0
        assert conn.client_voice_stop is True

        conn.voice_activation_handler = None
        await bridge._on_user_transcript(UserTranscript("解", False))
        assert len(calls) == 1
        assert session.cancelled == 1
        await bridge._on_user_transcript(UserTranscript("绑", False))
        assert len(calls) == 1
        assert session.cancelled == 2

        await bridge._on_user_transcript(UserTranscript("解绑", True))
        assert calls[-1] == ("unbind",)
        assert session.cancelled == 3

        conn.voice_activation_handler = None
        await bridge._on_user_transcript(UserTranscript("不要解绑", True))
        assert len(calls) == 2
        assert session.cancelled == 3

        conn.voice_activation_handler = None
        await bridge._on_user_transcript(UserTranscript("绑定技能", True))
        assert calls[-1] == ("skills", "好的，开始绑定技能。", False, ())
        assert session.cancelled == 4

    try:
        asyncio.run(scenario())
    finally:
        voice.start_unbind = original_unbind
        voice.start_skills_onboarding = original_skills


def test_fake_upstream_runs_weather_and_search():
    import websockets
    import core.handle.sendAudioHandle as send_audio_handle
    import core.providers.e2e.bridge as bridge_module

    sent_audio = []
    encoders = []

    def recording_encoder(sample_rate, channels, frame_ms):
        encoder = _RecordingEncoder(sample_rate, channels, frame_ms)
        encoders.append(encoder)
        return encoder

    async def fake_send_audio(conn, audios, frame_duration=60):
        frames = [audios] if isinstance(audios, bytes) else list(audios)
        sent_audio.extend(frames)

    async def fake_tts(conn, state, text=None):
        return None

    original_send = send_audio_handle.sendAudio
    original_tts = send_audio_handle.send_tts_message
    original_encoder = bridge_module.OpusEncoderUtils
    send_audio_handle.sendAudio = fake_send_audio
    send_audio_handle.send_tts_message = fake_tts
    bridge_module.OpusEncoderUtils = recording_encoder

    async def scenario(provider):
        captured = {"tools": [], "followups": []}
        played = asyncio.Event()

        async def next_client_message(ws):
            while True:
                message = json.loads(await asyncio.wait_for(ws.recv(), 5))
                if message.get("type") == "response.create":
                    captured["followups"].append(message)
                    instructions = ((message.get("response") or {}).get("instructions")) or ""
                    if instructions.startswith("请稍等"):
                        await ws.send(json.dumps({"type": "output_audio_buffer.stopped"}))
                    continue
                return message

        async def handler(ws):
            start = json.loads(await asyncio.wait_for(ws.recv(), 5))
            captured["start"] = start
            await ws.send(json.dumps({"type": "session.updated"}))
            captured["uplink"] = await next_client_message(ws)
            for name, call_id in (("get_weather", "c1"), ("web_search", "c2")):
                await ws.send(
                    json.dumps(
                        {
                            "type": "response.function_call_arguments.done",
                            "call_id": call_id,
                            "name": name,
                            "arguments": "{}",
                        }
                    )
                )
                captured["tools"].append(await next_client_message(ws))
            pcm = b"\x01\x00" * 2000
            event_type = "response.audio.delta" if provider == "qwen" else "response.output_audio.delta"
            await ws.send(json.dumps({"type": event_type, "delta": base64.b64encode(pcm).decode()}))
            await asyncio.wait_for(played.wait(), 5)

        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            conn = _conn(provider, f"ws://127.0.0.1:{port}")
            conn.ete_voice = "female"
            from core.providers.e2e.bridge import E2EBridge

            bridge = E2EBridge(conn)

            async def watch_send(conn_obj, audios, frame_duration=60):
                await fake_send_audio(conn_obj, audios, frame_duration)
                played.set()

            send_audio_handle.sendAudio = watch_send
            await bridge.ensure_started()
            assert conn.ete_active
            assert type(bridge.session).__name__.lower().startswith(provider)
            await bridge.feed_pcm(b"\x00\x00" * 320)
            await asyncio.wait_for(played.wait(), 5)
            await bridge.close()

        assert conn.func_handler.calls == ["get_weather", "web_search"]
        assert captured["uplink"]["type"] == "input_audio_buffer.append"
        start_blob = json.dumps(captured["start"])
        assert "enable_volc_websearch" not in start_blob
        assert "enable_search" not in start_blob
        if provider == "doubao":
            assert all(item["items"][0]["role"] == "tool" for item in captured["tools"])
            assert "北京晴" in captured["tools"][0]["items"][0]["content"][0]["text"]
        else:
            assert all(item["item"]["type"] == "function_call_output" for item in captured["tools"])
            assert captured["tools"][0]["item"]["output"] == "北京晴"
            assert captured["tools"][1]["item"]["output"] == "搜索结果"
            assert captured["followups"][0]["response"] == {}
            assert all("instructions" not in item.get("response", {}) for item in captured["followups"])
        assert sent_audio == [b"opus-frame"]
        assert encoders[-1].sample_rate == 24000
        assert len(encoders[-1].pcm) >= 24000 * 2 * 60 // 1000

    try:
        for provider in ("tencent", "doubao", "qwen"):
            sent_audio.clear()
            asyncio.run(scenario(provider))
    finally:
        send_audio_handle.sendAudio = original_send
        send_audio_handle.send_tts_message = original_tts
        bridge_module.OpusEncoderUtils = original_encoder


if __name__ == "__main__":
    import traceback

    failed = 0
    for name, test in list(globals().items()):
        if not name.startswith("test_") or not callable(test):
            continue
        try:
            test()
            print("ok", name)
        except Exception:
            failed += 1
            print("FAIL", name)
            traceback.print_exc()
    raise SystemExit(failed)
