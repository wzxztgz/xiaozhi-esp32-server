"""昵称抽取、主人称呼和性格模板选择。"""

import asyncio

from core.handle.voice_activation import (
    REPEAT,
    SKIP,
    VoiceActivationSession,
    apply_persona_voice,
    clean_supplement,
    confirm_intent,
    dispatch_skill_keyword,
    extract_nickname,
    extract_owner_title,
    keeps_current_persona_phrase,
    match_skill_command,
    parse_nickname_reply,
    parse_persona_catalog,
    persona_menu,
    resolve_auth_reply,
    resolve_persona,
    resolve_skill_retry,
    resolve_skills_request,
    resolve_supplement_confirm,
    resolve_supplement_turn,
    start_nickname_rebind,
    start_persona_rebind,
    start_supplement_rebind,
)
import core.handle.voice_activation as voice_activation


class _FakeLogger:
    def bind(self, **_kwargs):
        return self

    def info(self, *_args, **_kwargs):
        return None

    def warning(self, *_args, **_kwargs):
        return None


class _FakeConn:
    def __init__(self, reply):
        self.reply = reply
        self.calls = []
        self.logger = _FakeLogger()
        self.llm = self
        self.config = {}

    def response_no_stream(self, system_prompt, user_prompt):
        self.calls.append((system_prompt, user_prompt))
        if isinstance(self.reply, Exception):
            raise self.reply
        return self.reply

TEMPLATES = ["可爱女生", "甜美小源", "温婉珊珊", "霸道总裁", "英语老师"]


def test_parse_nickname_reply():
    assert parse_nickname_reply('{"nickname":"小智"}') == "小智"
    assert parse_nickname_reply('```json\n{"nickname":"豆豆"}\n```') == "豆豆"
    assert parse_nickname_reply('好的 {"nickname":"小美"}') == "小美"
    assert parse_nickname_reply('{"nickname":""}') is None
    assert parse_nickname_reply('{"nickname":"你的昵称是小智"}') is None
    assert parse_nickname_reply("小智") is None


def test_extract_nickname_uses_llm_for_sentences():
    conn = _FakeConn('{"nickname":"小智"}')
    assert asyncio.run(extract_nickname(conn, "你的昵称是小智")) == "小智"
    assert conn.calls and "你的昵称是小智" in conn.calls[0][1]

    corrected = _FakeConn('{"nickname":"小美"}')
    assert asyncio.run(extract_nickname(corrected, "不对，你的昵称是小美")) == "小美"


def test_extract_nickname_always_asks_the_model():
    conn = _FakeConn('{"intent":"answer","nickname":"小智"}')
    assert asyncio.run(extract_nickname(conn, "小智")) == "小智"
    assert conn.calls
    assert asyncio.run(extract_nickname(_FakeConn('{"intent":"answer","nickname":"小智"}'), "小智吧")) == "小智"
    assert asyncio.run(extract_nickname(_FakeConn('{"intent":"unclear","nickname":""}'), "确认")) is None
    assert asyncio.run(extract_nickname(_FakeConn('{"intent":"unclear","nickname":""}'), "不对")) is None
    assert asyncio.run(extract_nickname(_FakeConn('{"intent":"unclear","nickname":""}'), "你的昵称是")) is None
    long_name = "一二三四五六七八九十一二三"
    assert asyncio.run(extract_nickname(_FakeConn('{"intent":"answer","nickname":"' + long_name + '"}'), long_name)) is None
    failed = _FakeConn(RuntimeError("down"))
    assert asyncio.run(extract_nickname(failed, "就叫小美")) is None
    repeated = _FakeConn('{"intent":"repeat","nickname":""}')
    assert asyncio.run(extract_nickname(repeated, "没听清")) is REPEAT

    skipped = _FakeConn('{"intent":"skip","nickname":""}')
    assert asyncio.run(extract_nickname(skipped, "不想设置了")) is SKIP


def _guided_session(conn, stage, state):
    session = VoiceActivationSession(conn, stage=stage)
    session.state = state
    said = []

    async def _say(text):
        said.append(text)

    async def _send(_text):
        return None

    session._say = _say
    session._send_recognized_text = _send
    return session, said


def _greet_session(reply):
    """bind 开场的会话：把播报和「说完再连 ASR」都换成本地记录。"""
    conn = _FakeConn(reply)
    session = VoiceActivationSession(conn, stage="bind")
    said = []
    asked = []

    async def _say(text):
        said.append(text)

    async def _prompt(text):
        asked.append(text)

    async def _send(_text):
        return None

    session._say = _say
    session._prompt_and_listen = _prompt
    session._send_recognized_text = _send
    session.state = session.GREET
    return session, conn, said, asked


def test_activation_greets_before_asking_for_phone():
    """一开始先打招呼并问称呼，不直接要手机号。"""
    session, _conn, _said, asked = _greet_session('{"intent":"answer","title":"老板"}')

    async def _run():
        await session.start()
        session._idle_task.cancel()
        try:
            await session._idle_task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())
    assert session.state == session.GREET
    assert asked == ["你好，我是 X-Atom，新一代物理AI智能体，让AI走进现实。第一次见面，我该怎么称呼您呢？"]


def test_name_from_greeting_skips_the_owner_question_later():
    session, _conn, said, asked = _greet_session('{"intent":"answer","title":"老王"}')

    asyncio.run(session.handle_text("叫我老王"))
    assert session.owner_title == "老王"
    assert session.state == session.CONFIRM_GREET
    assert said == ["我称呼您为老王，对吗？"]

    session.conn = _FakeConn('{"intent":"accept","value":""}')
    asyncio.run(session.handle_text("对"))
    assert session.state == session.ASK_PHONE
    assert asked == ["好的，老王。请说出您的手机号码，一共十一位。"]

def test_greeting_without_a_name_stays_at_greeting():
    session, _conn, said, asked = _greet_session('{"intent":"unclear","title":""}')
    asyncio.run(session.handle_text("今天天气不错"))
    assert session.owner_title is None
    assert session.state == session.GREET
    assert asked == []
    assert "我该怎么称呼你" in said[-1]


def test_denied_title_keeps_asking_for_name():
    session, _conn, said, asked = _greet_session('{"intent":"answer","title":"老王"}')
    asyncio.run(session.handle_text("叫我老王"))

    session.conn = _FakeConn('{"intent":"decline","value":""}')
    asyncio.run(session.handle_text("不对"))
    assert session.owner_title is None
    assert session.state == session.GREET
    assert any("我该怎么称呼你" in text for text in said)

    session.conn = _FakeConn('{"intent":"unclear"}')
    asyncio.run(session.handle_text("今天天气不错"))
    assert session.state == session.GREET
    assert asked == []


def test_keeping_the_current_persona_is_offered_and_worded_as_no_change():
    conn = _FakeConn('{"intent":"unclear"}')
    for utterance in ("不换了", "就这个吧", "就当前这个", "不用换了，就这样"):
        assert asyncio.run(resolve_persona(conn, utterance, TEMPLATES)) == "可爱女生"
    assert conn.calls == []
    assert asyncio.run(resolve_persona(conn, "第二个", TEMPLATES)) is None
    assert "第一个" in conn.calls[-1][0]
    assert "就当前这个" in conn.calls[-1][0]

    session, said = _guided_session(conn, "role", VoiceActivationSession.ASK_PERSONA)
    session.persona_templates = TEMPLATES
    asyncio.run(session.handle_text("就这个吧"))
    assert session.state == session.CONFIRM_PERSONA
    assert session.persona_name == "可爱女生"
    assert said == ["性格就保持可爱女生，不换了，对吗？"]


def test_nickname_retries_give_progressively_clearer_hints():
    conn = _FakeConn('{"intent":"unclear","nickname":""}')
    session, said = _guided_session(conn, "nickname", VoiceActivationSession.ASK_NICKNAME)
    for _ in range(3):
        asyncio.run(session.handle_text("嗯。"))
    assert session.state == session.ASK_NICKNAME
    assert len(said) == 3
    assert len(set(said)) == 3  # 不再原样重复「没有听清昵称，请再说一次。」
    assert any("比如" in text for text in said)
    assert any("默认昵称" in text for text in said)


def test_misheard_short_name_is_corrected_in_one_turn():
    conn = _FakeConn('{"intent":"answer","nickname":"初期"}')
    session, said = _guided_session(conn, "nickname", VoiceActivationSession.ASK_NICKNAME)
    # ASR 把「初五」听成「初期」：模型按宽松候选返回 answer，直接进入确认。
    asyncio.run(session.handle_text("初期。"))
    assert session.state == session.CONFIRM_NICKNAME
    assert session.nickname == "初期"
    assert said == ["我的名字是初期，对吗？"]

    # 用户一句改口即可纠正。
    session.conn = _FakeConn('{"intent":"correct","value":"初五"}')
    asyncio.run(session.handle_text("不对，是初五"))
    assert session.nickname == "初五"
    assert session.state == session.CONFIRM_NICKNAME
    assert said[-1] == "我的名字是初五，对吗？"


def test_nickname_skip_uses_default():
    conn = _FakeConn('{"intent":"skip","nickname":""}')
    session, said = _guided_session(conn, "nickname", VoiceActivationSession.ASK_NICKNAME)
    asyncio.run(session.handle_text("算了"))
    assert session.state == session.CONFIRM_NICKNAME
    assert session.nickname == "助手"
    assert "助手" in said[-1]


def test_confirm_disabled_skips_greet_and_phone_readback():
    """系统参数关掉二次确认后，称呼和手机号不再回读。"""
    session, conn, said, asked = _greet_session('{"intent":"answer","title":"老王"}')
    conn.config = {"server": {"voice_activation": {"confirm_enabled": False}}}

    asyncio.run(session.handle_text("叫我老王"))
    assert session.owner_title == "老王"
    assert session.state == session.ASK_PHONE
    assert asked == ["好的，老王。请说出您的手机号码，一共十一位。"]
    assert said == []

    sent = []

    async def _send_sms(*_args, **_kwargs):
        sent.append(session.phone)

    session._send_sms = _send_sms
    asyncio.run(session._accept_phone("13800138000"))
    assert sent == ["13800138000"]
    assert session.state != session.CONFIRM_PHONE


def test_confirm_disabled_skips_nickname_and_persona_readback():
    conn = _FakeConn('{"intent":"answer","nickname":"豆豆"}')
    conn.config = {"server": {"voice_activation": {"confirm_enabled": False}}}
    session, said = _guided_session(conn, "nickname", VoiceActivationSession.ASK_NICKNAME)
    committed = []

    async def _commit():
        committed.append(session.nickname)

    session._commit_nickname = _commit
    asyncio.run(session.handle_text("叫你豆豆"))
    assert committed == ["豆豆"]
    assert session.state == session.ASK_NICKNAME
    assert said == []

    persona_conn = _FakeConn('{"intent":"answer","template":"可爱女生"}')
    persona_conn.config = {"server": {"voice_activation": {"confirm_enabled": False}}}
    persona, persona_said = _guided_session(
        persona_conn, "role", VoiceActivationSession.ASK_PERSONA
    )
    persona.persona_templates = TEMPLATES
    asked_supplement = []

    async def _ask_supplement():
        asked_supplement.append(persona.persona_name)
        persona.state = persona.ASK_SUPPLEMENT

    persona._ask_supplement = _ask_supplement
    asyncio.run(persona.handle_text("不用换了，就这样"))
    assert asked_supplement == ["可爱女生"]
    assert persona.state == persona.ASK_SUPPLEMENT
    assert persona_said == []


def test_misheard_owner_title_is_corrected_in_one_turn():
    conn = _FakeConn('{"intent":"answer","title":"一维"}')
    session, said = _guided_session(conn, "bind", VoiceActivationSession.GREET)
    # ASR 误识别的称呼：模型按宽松候选返回 answer，直接进入确认。
    asyncio.run(session.handle_text("一维。"))
    assert session.state == session.CONFIRM_GREET
    assert session.owner_title == "一维"
    assert said == ["我称呼您为一维，对吗？"]

    # 用户一句改口即可纠正。
    session.conn = _FakeConn('{"intent":"correct","value":"李工"}')
    asyncio.run(session.handle_text("不对，叫我李工"))
    assert session.owner_title == "李工"
    assert session.state == session.CONFIRM_GREET
    assert said[-1] == "我称呼您为李工，对吗？"


def test_owner_skip_keeps_greeting():
    conn = _FakeConn('{"intent":"skip","title":""}')
    session, said = _guided_session(conn, "bind", VoiceActivationSession.GREET)
    asyncio.run(session.handle_text("算了"))
    assert session.state == session.GREET
    assert session.owner_title is None
    assert "我该怎么称呼你" in said[-1]


def test_extract_owner_title():
    bare = _FakeConn('{"intent":"answer","title":"老板"}')
    assert asyncio.run(extract_owner_title(bare, "老板")) == "老板"
    assert bare.calls
    assert asyncio.run(extract_owner_title(_FakeConn('{"intent":"answer","title":"老板"}'), "嗯，老板")) == "老板"
    assert asyncio.run(extract_owner_title(_FakeConn('{"intent":"unclear","title":""}'), "确认")) is None

    called = _FakeConn('{"title":"张先生"}')
    assert asyncio.run(extract_owner_title(called, "你可以称呼我为张先生")) == "张先生"
    assert called.calls and "你可以称呼我为张先生" in called.calls[0][1]

    corrected = _FakeConn('{"title":"妈妈"}')
    assert asyncio.run(extract_owner_title(corrected, "不对，叫我妈妈")) == "妈妈"
    assert asyncio.run(extract_owner_title(_FakeConn('{"title":""}'), "我该怎么称呼您呢")) is None
    assert asyncio.run(extract_owner_title(_FakeConn(RuntimeError("down")), "叫我老板")) is None

    skipped = _FakeConn('{"intent":"skip","title":""}')
    assert asyncio.run(extract_owner_title(skipped, "不想设置了")) is SKIP


def test_persona_catalog_keeps_voice_codes():
    names, voices = parse_persona_catalog(
        [
            {"name": "可爱女生", "voice": "saturn_zh_female_keainvsheng_tob"},
            {"name": "霸道总裁", "voice": "ICL_uranus_zh_male_badaozongcai_tob"},
            {"name": "英语老师", "voice": "zh_female_vv_uranus_bigtts"},
        ]
    )
    assert names == ["可爱女生", "霸道总裁", "英语老师"]
    assert voices["霸道总裁"] == "ICL_uranus_zh_male_badaozongcai_tob"
    assert voices["英语老师"] == "zh_female_vv_uranus_bigtts"
    plain, empty = parse_persona_catalog(["可爱女生"])
    assert plain == ["可爱女生"]
    assert empty == {}


def test_asr_keeps_speech_until_reconnect():
    from core.providers.asr.doubao_stream import merge_replay, stash_unsent

    buffer = []
    for index in range(40):
        stash_unsent(buffer, index, speaking=False)
    assert buffer == list(range(10, 40))
    for index in range(40, 45):
        stash_unsent(buffer, index, speaking=True)
    assert buffer[0] == 10
    assert buffer[-1] == 44

    replay = merge_replay([1, 2, 3], [4])
    assert replay == [1, 2, 3, 4]
    assert merge_replay([], [9]) == [9]


def test_utterance_end_keeps_asr_socket():
    from core.providers.asr.doubao_stream import ASRProvider, playback_blocks_upload

    provider = ASRProvider(
        {"appid": "1", "access_token": "token", "sample_rate": 16000},
        True,
    )
    socket = object()
    provider.asr_ws = socket
    provider.is_processing = True
    provider._is_stopping = False
    provider._recent = [b"a"]
    provider._unsent = [b"b"]
    provider.stop_ws_connection()
    assert provider.asr_ws is socket
    assert provider.is_processing is True
    assert provider._recent == []
    assert provider._unsent == []

    blocked, resume_at = playback_blocks_upload(True, False, False, 10.0, 0.0, True)
    assert blocked is True
    assert resume_at == 11.0
    blocked, resume_at = playback_blocks_upload(False, False, False, 10.5, resume_at, True)
    assert blocked is True
    blocked, _ = playback_blocks_upload(False, False, False, 11.0, resume_at, True)
    assert blocked is False
    blocked, _ = playback_blocks_upload(True, True, False, 10.0, 0.0, True)
    assert blocked is False
    blocked, _ = playback_blocks_upload(True, False, False, 10.0, 0.0, True, realtime=True)
    assert blocked is False
    blocked, resume_at = playback_blocks_upload(True, False, False, 10.0, 0.0, False)
    assert blocked is True
    assert resume_at == 10.0
    blocked, _ = playback_blocks_upload(False, False, False, 10.1, resume_at, False)
    assert blocked is False


def test_apply_persona_voice_updates_tts():
    class _TTS:
        voice = "old"

    tts = _TTS()
    assert apply_persona_voice(tts, "ICL_uranus_zh_male_badaozongcai_tob") is True
    assert tts.voice == "ICL_uranus_zh_male_badaozongcai_tob"
    assert apply_persona_voice(tts, "") is False


def test_selecting_badaozongcai_persona_switches_tts_voice():
    class _TTS:
        voice = "saturn_zh_female_keainvsheng_tob"

    said = []
    conn = _FakeConn('{"intent":"answer","template":"霸道总裁"}')
    conn.tts = _TTS()
    session = VoiceActivationSession(conn, stage="role")
    session.persona_templates = list(TEMPLATES)
    session.persona_voices = {
        "可爱女生": "saturn_zh_female_keainvsheng_tob",
        "霸道总裁": "ICL_uranus_zh_male_badaozongcai_tob",
    }

    async def _say(text):
        said.append(text)

    session._say = _say
    asyncio.run(session._handle_persona_turn("选霸道总裁"))
    assert session.persona_name == "霸道总裁"
    assert conn.tts.voice == "ICL_uranus_zh_male_badaozongcai_tob"
    assert said == ["性格用霸道总裁，对吗？"]


def test_sync_refreshed_tts_voice_updates_config_and_active_tts():
    from core.handle.voice_activation import sync_refreshed_tts_voice

    class _TTS:
        voice = "saturn_zh_female_keainvsheng_tob"

    config = {
        "selected_module": {"TTS": "TTS_HSDSTTS_V2"},
        "TTS": {"TTS_HSDSTTS_V2": {"private_voice": "saturn_zh_female_keainvsheng_tob"}},
    }
    tts = _TTS()
    updated = sync_refreshed_tts_voice(
        config,
        tts,
        {
            "selected_module": {"TTS": "TTS_HSDSTTS_V2"},
            "TTS": {
                "TTS_HSDSTTS_V2": {
                    "private_voice": "ICL_uranus_zh_male_badaozongcai_tob"
                }
            },
        },
    )
    assert updated is True
    assert config["TTS"]["TTS_HSDSTTS_V2"]["private_voice"] == "ICL_uranus_zh_male_badaozongcai_tob"
    assert tts.voice == "ICL_uranus_zh_male_badaozongcai_tob"


def test_resolve_persona_always_asks_the_model():
    named = _FakeConn('{"intent":"answer","template":"英语老师"}')
    assert asyncio.run(resolve_persona(named, "英语老师", TEMPLATES)) == "英语老师"
    assert named.calls
    indexed = _FakeConn('{"intent":"answer","template":"霸道总裁"}')
    assert asyncio.run(resolve_persona(indexed, "第四个", TEMPLATES)) == "霸道总裁"
    assert indexed.calls

    described = _FakeConn('{"intent":"answer","template":"温婉珊珊"}')
    assert asyncio.run(resolve_persona(described, "我想要那个杭州女生", TEMPLATES)) == "温婉珊珊"
    refused = _FakeConn('{"intent":"unclear","template":""}')
    assert asyncio.run(resolve_persona(refused, "不要英语老师", TEMPLATES)) is None
    assert asyncio.run(resolve_persona(_FakeConn('{"intent":"unclear","template":"外星人不存在"}'), "今天天气不错", TEMPLATES)) is None
    assert asyncio.run(resolve_persona(_FakeConn('{"intent":"repeat","template":""}'), "没听清", TEMPLATES)) is REPEAT


def test_supplement_always_asks_the_model():
    ended = _FakeConn('{"action":"end"}')
    assert asyncio.run(resolve_supplement_turn(ended, "没有")) == ("end", "")
    assert ended.calls
    assert "没有" in ended.calls[0][1]
    direct = _FakeConn('{"action":"content","text":"说话温柔一点"}')
    assert asyncio.run(resolve_supplement_turn(direct, "说话温柔一点")) == ("content", "说话温柔一点")
    assert direct.calls
    # 先说没有、后面又给了要求：仍然算补充内容
    mixed = _FakeConn('{"action":"content","text":"说话温柔一点"}')
    assert asyncio.run(resolve_supplement_turn(mixed, "没有，说话温柔一点")) == ("content", "说话温柔一点")
    assert asyncio.run(resolve_supplement_turn(_FakeConn('{"action":"repeat"}'), "没听清")) == ("repeat", "")
    assert asyncio.run(resolve_supplement_turn(_FakeConn('{"action":"unclear"}'), "嗯")) == ("unclear", "")
    failed = _FakeConn(RuntimeError("down"))
    assert asyncio.run(resolve_supplement_turn(failed, "少讲道理")) == ("unclear", "")


def test_supplement_confirm_asks_the_model():
    accepted = _FakeConn('{"intent":"accept"}')
    assert asyncio.run(resolve_supplement_confirm(accepted, "对", "说话温柔一点")) == ("accept", "")
    assert accepted.calls
    assert "说话温柔一点" in accepted.calls[0][1]
    more = _FakeConn('{"intent":"more","text":"少讲道理"}')
    assert asyncio.run(resolve_supplement_confirm(more, "还要加一句，少讲道理", "说话温柔一点")) == (
        "more",
        "少讲道理",
    )
    assert asyncio.run(resolve_supplement_confirm(_FakeConn('{"intent":"restart"}'), "不对", "说话温柔一点")) == (
        "restart",
        "",
    )


def _supplement_session(conn):
    session = VoiceActivationSession(conn, stage="role")
    session.state = session.ASK_SUPPLEMENT
    said = []
    saved = []

    async def _say(text):
        said.append(text)

    async def _send(_text):
        return None

    async def _save(supplement):
        saved.append(supplement)

    session._say = _say
    session._send_recognized_text = _send
    session._save_role = _save
    return session, said, saved


def test_supplement_collects_several_sentences_until_end():
    """用户一句一句补充，说「没有了」之前不提交。"""
    conn = _FakeConn('{"action":"content","text":"说话温柔一点"}')
    session, said, saved = _supplement_session(conn)
    asyncio.run(session.handle_text("说话温柔一点"))
    assert session.supplement_parts == ["说话温柔一点"]
    assert session.state == session.ASK_SUPPLEMENT
    assert saved == []
    assert said[-1].startswith("好的，记下了")

    session.conn = _FakeConn('{"action":"content","text":"少讲道理"}')
    asyncio.run(session.handle_text("还有，少讲道理"))
    assert session.supplement_parts == ["说话温柔一点", "少讲道理"]
    assert saved == []

    session.conn = _FakeConn('{"action":"end"}')
    asyncio.run(session.handle_text("没有了"))
    assert saved == ["说话温柔一点。少讲道理"]
    assert "记下的补充是：" not in "".join(said)
    assert "对吗？" not in "".join(said)


def test_supplement_end_without_content_saves_directly():
    """性格已确认过；没有补充时也不再整体再问一次。"""
    conn = _FakeConn('{"action":"end"}')
    session, said, saved = _supplement_session(conn)
    asyncio.run(session.handle_text("没有"))
    assert saved == [""]
    assert "那就用刚才选的角色，可以吗？" not in said


def test_supplement_stops_at_the_eighty_char_limit():
    long_text = "一" * 79
    conn = _FakeConn('{"action":"content","text":"' + long_text + '"}')
    session, said, saved = _supplement_session(conn)
    asyncio.run(session.handle_text(long_text))
    assert session.supplement_parts == [long_text]

    over = _FakeConn('{"action":"content","text":"再多一句"}')
    session.conn = over
    asyncio.run(session.handle_text("再多一句"))
    assert session.supplement_parts == [long_text]
    assert any("八十个字" in text for text in said)


def test_supplement_repeat_keeps_what_was_collected():
    conn = _FakeConn('{"action":"repeat"}')
    session, said, saved = _supplement_session(conn)
    session.supplement_parts = ["说话温柔一点"]
    asyncio.run(session.handle_text("你再说一遍"))
    assert session.state == session.ASK_SUPPLEMENT
    assert session.supplement_parts == ["说话温柔一点"]
    assert saved == []
    assert "已经记下的补充是：说话温柔一点" in said[-1]


def test_config_finished_reboots_without_asking():
    """配置完毕不再确认：播报「配置完毕，设备即将重启」后直接重启。"""
    said = []
    posts = []
    rebooted = []
    conn = _skill_conn("skills")
    session = VoiceActivationSession(conn, stage="skills")
    conn.voice_activation_handler = session

    async def _post(path, payload):
        posts.append(path)

    async def _say(text):
        said.append(text)

    async def _reboot():
        rebooted.append(True)

    session._post = _post
    session._say = _say
    session._reboot_device = _reboot
    asyncio.run(session._finish_skills_and_reboot("瑞幸咖啡已开通。"))
    assert posts == ["/device/voice-activation/skills/complete"]
    assert said == ["瑞幸咖啡已开通。配置完毕，设备即将重启。"]
    assert "是否重启" not in "".join(said)
    assert rebooted == [True]
    assert session.state == session.REBOOTING
    assert conn.voice_onboarding is None
    assert conn.skills_pending is False


def test_nickname_commit_restates_the_name_before_persona():
    """昵称写入后复述「好的，我叫xxx」，二次确认开关不影响这句。"""
    said = []
    begun = []
    conn = _FakeConn("{}")
    conn.config = {"server": {"voice_activation": {"confirm_enabled": False}}}
    conn.headers = {"device-id": "aa:bb"}

    async def _refresh():
        return None

    conn.refresh_agent_prompt = _refresh
    session = VoiceActivationSession(conn, stage="nickname")
    session.nickname = "豆豆"

    async def _post(path, payload):
        assert path == "/device/voice-activation/nickname"
        assert payload["nickname"] == "豆豆"

    async def _say(text):
        said.append(text)

    async def _begin():
        begun.append(session.stage)

    session._post = _post
    session._say = _say
    session._begin_persona = _begin
    asyncio.run(session._commit_nickname())
    assert said == ["好的，我叫豆豆。"]
    assert begun == ["role"]


def test_keep_current_persona_phrases_do_not_select_another_role():
    assert keeps_current_persona_phrase("不换了", TEMPLATES)
    assert keeps_current_persona_phrase("就这个吧", TEMPLATES)
    assert keeps_current_persona_phrase("就当前这个", TEMPLATES)
    assert not keeps_current_persona_phrase("就这个霸道总裁", TEMPLATES)
    assert not keeps_current_persona_phrase("不要第二个", TEMPLATES)


def test_nickname_rebind_finishes_without_role_or_skills():
    """日常换昵称只改名字，确认后回到聊天，不进入角色或技能引导。"""
    said = []
    posts = []
    refreshed = []
    conn = _skill_conn("done")

    async def _refresh():
        refreshed.append(True)

    conn.refresh_agent_prompt = _refresh
    session = VoiceActivationSession(conn, stage="nickname", profile_rebind=True)
    conn.voice_activation_handler = session
    session.nickname = "豆豆"

    async def _post(path, payload):
        posts.append((path, payload))

    async def _say(text):
        said.append(text)

    session._post = _post
    session._say = _say
    asyncio.run(session._commit_nickname())
    assert posts == [("/device/voice-activation/nickname", {"macAddress": "aa:bb", "nickname": "豆豆"})]
    assert refreshed == [True]
    assert said == ["好，以后叫我豆豆。现在可以开始聊天了。"]
    assert conn.voice_activation_handler is None
    assert session.stage == "nickname"
    assert conn.voice_onboarding == "done"


def test_persona_rebind_finishes_without_skills():
    """日常换性格只改角色设定，保存后回到聊天，不进入技能引导。"""
    said = []
    posts = []
    refreshed = []
    conn = _skill_conn("done")
    conn.config = {"prompt": "默认角色\n[主人称呼]\n请称呼用户为「老板」。"}

    async def _refresh():
        refreshed.append(True)

    conn.refresh_agent_prompt = _refresh
    session = VoiceActivationSession(conn, stage="role", profile_rebind=True)
    conn.voice_activation_handler = session
    session.persona_name = "温婉珊珊"
    session.owner_title = "老板"

    async def _post(path, payload):
        posts.append((path, payload))

    async def _say(text):
        said.append(text)

    session._post = _post
    session._say = _say
    asyncio.run(session._save_role("说话温柔一点"))
    assert posts == [(
        "/device/voice-activation/role",
        {
            "macAddress": "aa:bb",
            "ownerTitle": "老板",
            "templateName": "温婉珊珊",
            "supplement": "说话温柔一点",
        },
    )]
    assert refreshed == [True]
    assert said == ["好，性格已经换成温婉珊珊。现在可以开始聊天了。"]
    assert conn.voice_activation_handler is None
    assert session.stage == "role"
    assert conn.voice_onboarding == "done"


def test_dispatch_profile_rebind_keywords():
    conn = _skill_conn("done")
    started = []

    async def _nick(target):
        started.append(("nickname", target))

    async def _persona(target):
        started.append(("persona", target))

    async def _supplement(target):
        started.append(("supplement", target))

    original_nick = voice_activation.start_nickname_rebind
    original_persona = voice_activation.start_persona_rebind
    original_supplement = voice_activation.start_supplement_rebind
    voice_activation.start_nickname_rebind = _nick
    voice_activation.start_persona_rebind = _persona
    voice_activation.start_supplement_rebind = _supplement
    try:
        assert asyncio.run(dispatch_skill_keyword(conn, ("rebind_nickname", []))) is True
        assert asyncio.run(dispatch_skill_keyword(conn, ("rebind_persona", []))) is True
        assert asyncio.run(dispatch_skill_keyword(conn, ("rebind_supplement", []))) is True
        assert started == [("nickname", conn), ("persona", conn), ("supplement", conn)]
    finally:
        voice_activation.start_nickname_rebind = original_nick
        voice_activation.start_persona_rebind = original_persona
        voice_activation.start_supplement_rebind = original_supplement


def test_supplement_rebind_finishes_without_changing_template():
    """日常补充性格只改补充设定，不走性格模板选择，也不进技能引导。"""
    said = []
    posts = []
    refreshed = []
    conn = _skill_conn("done")
    conn.config = {"prompt": "默认角色\n[主人称呼]\n请称呼用户为「老板」。\n[补充设定]\n旧的补充"}

    async def _refresh():
        refreshed.append(True)

    conn.refresh_agent_prompt = _refresh
    session = VoiceActivationSession(
        conn, stage="role", profile_rebind=True, supplement_only=True
    )
    conn.voice_activation_handler = session

    async def _post(path, payload):
        posts.append((path, payload))

    async def _say(text):
        said.append(text)

    session._post = _post
    session._say = _say
    asyncio.run(session._save_role("说话温柔一点"))
    assert posts == [(
        "/device/voice-activation/role/supplement",
        {"macAddress": "aa:bb", "supplement": "说话温柔一点"},
    )]
    assert refreshed == [True]
    assert said == ["好，性格补充已经改好了。现在可以开始聊天了。"]
    assert conn.voice_activation_handler is None
    assert conn.voice_onboarding == "done"


def test_start_supplement_rebind_asks_for_supplement():
    said = []
    conn = _skill_conn("done")
    conn.config = {"prompt": "默认角色\n[主人称呼]\n请称呼用户为「老板」。"}

    original_say = VoiceActivationSession._say

    async def _patched_say(self, text):
        said.append(text)

    VoiceActivationSession._say = _patched_say
    try:
        asyncio.run(start_supplement_rebind(conn))
    finally:
        VoiceActivationSession._say = original_say
    handler = conn.voice_activation_handler
    assert isinstance(handler, VoiceActivationSession)
    assert handler._profile_rebind is True
    assert handler._supplement_only is True
    assert handler.state == handler.ASK_SUPPLEMENT
    assert any("重新补充角色性格" in text for text in said)
    assert any("补充角色性格" in text for text in said)
    handler._idle_task.cancel()


def test_start_nickname_rebind_asks_for_name():
    said = []
    conn = _skill_conn("done")

    async def _say(text):
        said.append(text)

    original_init_say = VoiceActivationSession._say

    async def _patched_say(self, text):
        said.append(text)

    VoiceActivationSession._say = _patched_say
    try:
        asyncio.run(start_nickname_rebind(conn))
    finally:
        VoiceActivationSession._say = original_init_say
    handler = conn.voice_activation_handler
    assert isinstance(handler, VoiceActivationSession)
    assert handler._profile_rebind is True
    assert handler.stage == "nickname"
    assert any("重新设置助手昵称" in text for text in said)
    assert any("给我起个名字吧" in text for text in said)
    handler._idle_task.cancel()


def test_start_persona_rebind_loads_templates():
    said = []
    posts = []
    conn = _skill_conn("done")
    conn.config = {"prompt": "默认角色\n[主人称呼]\n请称呼用户为「老板」。"}

    async def _post(path, payload):
        posts.append(path)
        return [
            {"name": "可爱女生", "voice": "v1"},
            {"name": "温婉珊珊", "voice": "v2"},
        ]

    original_say = VoiceActivationSession._say
    original_post = VoiceActivationSession._post

    async def _patched_say(self, text):
        said.append(text)

    async def _patched_post(self, path, payload):
        return await _post(path, payload)

    VoiceActivationSession._say = _patched_say
    VoiceActivationSession._post = _patched_post
    try:
        asyncio.run(start_persona_rebind(conn))
    finally:
        VoiceActivationSession._say = original_say
        VoiceActivationSession._post = original_post
    handler = conn.voice_activation_handler
    assert isinstance(handler, VoiceActivationSession)
    assert handler._profile_rebind is True
    assert handler.stage == "role"
    assert handler.owner_title == "老板"
    assert posts == ["/device/voice-activation/role/templates"]
    assert any("重新选择性格" in text for text in said)
    assert any("可爱女生" in text for text in said)
    handler._idle_task.cancel()


def test_complete_failure_waits_for_retry_before_reboot():
    conn = _skill_conn("skills")
    session = VoiceActivationSession(conn, stage="skills")
    said = []
    rebooted = []

    async def _post(path, payload):
        raise RuntimeError("API返回错误: complete 失败")

    async def _say(text):
        said.append(text)

    async def _reboot():
        rebooted.append(True)

    session._post = _post
    session._say = _say
    session._reboot_device = _reboot
    asyncio.run(session._finish_skills_and_reboot())
    assert said == ["刚才没能保存技能配置进度，要我再试一次吗？"]
    assert rebooted == []
    assert session.state == session.RETRY_SKILLS_COMPLETE
    assert conn.voice_onboarding == "skills"
    assert conn.skills_pending is True


def test_empty_auth_queue_goes_straight_to_reboot():
    conn = _skill_conn("skills")
    session = VoiceActivationSession(conn, stage="skills", include_auth=True)
    session.auth_queue = []
    session.auth_done = ["瑞幸咖啡"]
    session.auth_succeeded = ["瑞幸咖啡"]
    finished = []

    async def _finish(prefix):
        finished.append(prefix)

    session._finish_skills_and_reboot = _finish
    asyncio.run(session._run_next_auth())
    assert finished == ["瑞幸咖啡已开通。"]


def test_rebooting_state_ignores_user_text():
    """播报「即将重启」后到重启下发之间，用户输入不再触发任何提问。"""
    conn = _FakeConn('{"intent":"accept","value":""}')
    session, said = _guided_session(conn, "skills", VoiceActivationSession.REBOOTING)
    asyncio.run(session.handle_text("不要重启"))
    assert conn.calls == []
    assert said == []
    assert session.state == session.REBOOTING


def test_skill_command_ignores_negation_and_questions():
    refused = _FakeConn('{"intent":"none"}')
    assert asyncio.run(resolve_skills_request(refused, "不要绑定技能")) is None
    assert refused.calls
    assert asyncio.run(resolve_skills_request(_FakeConn('{"intent":"none"}'), "绑定技能是什么意思")) is None

    bare = _FakeConn('{"intent":"bind"}')
    assert asyncio.run(resolve_skills_request(bare, "绑定技能。")) == ("bind", [])
    named = _FakeConn('{"intent":"bind","services":["luckin","tesla","unknown"]}')
    assert asyncio.run(resolve_skills_request(named, "绑定瑞幸和特斯拉")) == ("bind", ["luckin"])
    only_tesla = _FakeConn('{"intent":"rebind","services":["tesla"]}')
    assert asyncio.run(resolve_skills_request(only_tesla, "绑定特斯拉")) == ("blocked", [])
    assert bare.calls
    unrelated = _FakeConn('{"intent":"none"}')
    assert asyncio.run(resolve_skills_request(unrelated, "今天天气不错")) is None
    assert unrelated.calls


def test_finished_chat_matches_skill_keywords_without_llm():
    refused = _FakeConn('{"intent":"none"}')
    assert match_skill_command(refused, "不要绑定技能") is None
    assert match_skill_command(refused, "绑定技能是什么意思") is None
    assert match_skill_command(refused, "能不绑定吗") is None
    assert match_skill_command(refused, "先别开通") is None
    assert not refused.calls

    bare = _FakeConn('{"intent":"bind"}')
    assert match_skill_command(bare, "绑定技能。") == ("bind", [])
    assert match_skill_command(bare, "帮我绑定一下技能") == ("bind", [])
    assert match_skill_command(bare, "重新绑定技能") == ("rebind", [])
    assert match_skill_command(bare, "重新绑定瑞幸") == ("rebind", ["luckin"])
    assert not bare.calls

    named = _FakeConn('{"intent":"none"}')
    assert match_skill_command(named, "绑定瑞幸和特斯拉") == ("bind", ["luckin"])
    assert match_skill_command(named, "绑定特斯拉") == ("blocked", [])
    assert match_skill_command(named, "今天天气不错") is None
    assert match_skill_command(named, "帮我解绑") == ("unbind", [])
    assert match_skill_command(named, "解除绑定技能") == ("unbind", [])
    assert match_skill_command(named, "解绑一下") == ("unbind", [])
    assert match_skill_command(named, "不要解绑") is None
    assert match_skill_command(named, "不要解除绑定") is None
    assert match_skill_command(named, "解绑是什么意思") is None
    assert match_skill_command(named, "能不解绑吗") is None
    assert match_skill_command(named, "重新绑定技能") == ("rebind", [])
    assert match_skill_command(named, "换昵称") == ("rebind_nickname", [])
    assert match_skill_command(named, "更换昵称") == ("rebind_nickname", [])
    assert match_skill_command(named, "重新绑定昵称") == ("rebind_nickname", [])
    assert match_skill_command(named, "改个名字") == ("rebind_nickname", [])
    assert match_skill_command(named, "换性格") == ("rebind_persona", [])
    assert match_skill_command(named, "更换角色性格") == ("rebind_persona", [])
    assert match_skill_command(named, "重新绑定性格") == ("rebind_persona", [])
    assert match_skill_command(named, "换个角色") == ("rebind_persona", [])
    assert match_skill_command(named, "补充性格") == ("rebind_supplement", [])
    assert match_skill_command(named, "性格补充") == ("rebind_supplement", [])
    assert match_skill_command(named, "重新补充性格") == ("rebind_supplement", [])
    assert match_skill_command(named, "重新补充") == ("rebind_supplement", [])
    assert match_skill_command(named, "不要换昵称") is None
    assert match_skill_command(named, "不要换个昵称") is None
    assert match_skill_command(named, "换昵称是什么意思") is None
    assert match_skill_command(named, "不要换性格") is None
    assert match_skill_command(named, "不要换个角色") is None
    assert match_skill_command(named, "不要补充性格") is None
    assert match_skill_command(named, "补充性格是什么意思") is None
    assert not named.calls


def test_skill_rebind_keywords_not_stolen_by_profile_rebind():
    """换昵称/换性格/补充不能抢走重新绑定技能的口令。"""
    conn = _FakeConn('{"intent":"none"}')
    assert match_skill_command(conn, "重新绑定") == ("rebind", [])
    assert match_skill_command(conn, "帮我重新绑定") == ("rebind", [])
    assert match_skill_command(conn, "重新绑定技能") == ("rebind", [])
    assert match_skill_command(conn, "重新绑定一下技能") == ("rebind", [])
    assert match_skill_command(conn, "重新开通技能") == ("rebind", [])
    assert match_skill_command(conn, "再绑一次") == ("rebind", [])
    assert match_skill_command(conn, "重绑") == ("rebind", [])
    assert match_skill_command(conn, "重新绑定瑞幸") == ("rebind", ["luckin"])
    assert match_skill_command(conn, "重新绑定滴滴") == ("blocked", ["didi"])
    assert match_skill_command(conn, "重新绑定瑞幸和滴滴") == ("rebind", ["luckin"])
    assert match_skill_command(conn, "绑定技能") == ("bind", [])
    # 同时提到技能时，仍走技能重绑，不进换昵称/换性格。
    assert match_skill_command(conn, "重新绑定技能和昵称") == ("rebind", [])
    assert match_skill_command(conn, "重新绑定性格技能") == ("rebind", [])
    assert not conn.calls


def test_dispatch_skill_rebind_still_starts_skills_onboarding():
    conn = _skill_conn("done")
    started = []

    async def _skills(target, announce=None, rebind=False, services=None):
        started.append((announce, rebind, tuple(services or [])))

    original = voice_activation.start_skills_onboarding
    voice_activation.start_skills_onboarding = _skills
    try:
        assert asyncio.run(dispatch_skill_keyword(conn, ("rebind", []))) is True
        assert asyncio.run(dispatch_skill_keyword(conn, ("rebind", ["luckin"]))) is True
        assert asyncio.run(dispatch_skill_keyword(conn, ("bind", []))) is True
    finally:
        voice_activation.start_skills_onboarding = original
    assert started == [
        ("好的，重新绑定授权技能。", True, ()),
        ("好的，重新绑定授权技能。", True, ("luckin",)),
        ("好的，开始绑定技能。", False, ()),
    ]


def test_unbind_keyword_asks_before_deleting():
    said = []
    posts = []
    rebooted = []
    conn = _skill_conn("done")
    session = VoiceActivationSession(conn, stage="skills")
    session.state = session.RETRY_SKILLS
    conn.voice_activation_handler = session
    codes = iter(["1608", "9527", "3341"])
    original_code = voice_activation._new_unbind_code
    voice_activation._new_unbind_code = lambda: next(codes)

    async def _post(path, payload):
        posts.append((path, payload))

    async def _say(text):
        said.append(text)

    async def _reboot(failure_prompt=None):
        rebooted.append(failure_prompt)

    async def _send(_text):
        return None

    session._post = _post
    session._say = _say
    session._send_recognized_text = _send
    session._reboot_device = _reboot
    try:
        asyncio.run(session.handle_text("帮我解绑"))
        assert posts == []
        assert rebooted == []
        assert session.state == session.CONFIRM_UNBIND
        assert said == ["解绑会删除技能绑定，设备也会重启。请复述验证码：1，6，0，8。"]

        asyncio.run(session.handle_text("确认"))
        assert posts == []
        assert said[-1] == "验证码不正确。请复述新的验证码：9，5，2，7。"

        asyncio.run(session.handle_text("再说一遍"))
        assert posts == []
        assert said[-1] == "解绑会删除技能绑定，设备也会重启。请复述验证码：9，5，2，7。"

        asyncio.run(session.handle_text("1608"))
        assert posts == []
        assert said[-1].startswith("验证码不正确。")

        asyncio.run(session.handle_text(session._unbind_code))
        assert posts == [("/device/voice-activation/unbind", {"macAddress": "aa:bb"})]
        assert said[-1] == "解绑成功。设备即将重启。"
        assert rebooted == ["自动重启没成功，请手动重启设备。"]
        assert session.state == session.REBOOTING
        assert conn.voice_onboarding is None
    finally:
        voice_activation._new_unbind_code = original_code


def test_unbind_cancel_returns_to_the_previous_step():
    said = []
    posts = []
    conn = _skill_conn("skills")
    session = VoiceActivationSession(conn, stage="skills")
    session.state = session.ASK_AUTH_CODE
    conn.voice_activation_handler = session

    async def _post(path, _payload):
        posts.append(path)

    async def _say(text):
        said.append(text)

    async def _send(_text):
        return None

    session._post = _post
    session._say = _say
    session._send_recognized_text = _send
    asyncio.run(session.handle_text("解绑"))
    asyncio.run(session.handle_text("取消"))
    assert posts == []
    assert session.state == session.ASK_AUTH_CODE
    assert conn.voice_activation_handler is session
    assert said[-1] == "好的，那先不解绑。"


def test_unbind_failure_does_not_reboot():
    said = []
    rebooted = []
    conn = _skill_conn("skills")
    session = VoiceActivationSession(conn, stage="skills")
    conn.voice_activation_handler = session

    async def _post(_path, _payload):
        raise RuntimeError("删除设备失败")

    async def _say(text):
        said.append(text)

    async def _reboot(failure_prompt=None):
        rebooted.append(failure_prompt)

    session._post = _post
    session._say = _say
    session._reboot_device = _reboot
    asyncio.run(session.perform_unbind())
    assert said == ["解绑失败，已恢复原来的绑定。"]
    assert rebooted == []
    assert conn.voice_activation_handler is session
    assert session.state != session.REBOOTING


def test_unbind_sms_hook_blocks_until_enabled():
    said = []
    posts = []
    conn = _skill_conn("done")
    session = VoiceActivationSession(conn, stage="skills")
    session._unbind_standalone = True
    conn.voice_activation_handler = session

    async def _post(path, _payload):
        posts.append(path)

    async def _say(text):
        said.append(text)

    session._post = _post
    session._say = _say
    voice_activation.UNBIND_SMS_VERIFY_ENABLED = True
    try:
        asyncio.run(session.perform_unbind())
    finally:
        voice_activation.UNBIND_SMS_VERIFY_ENABLED = False
    assert voice_activation.UNBIND_SMS_VERIFY_ENABLED is False
    assert posts == []
    assert said == ["解绑前需要短信验证，这项校验还没开放。"]
    assert conn.voice_activation_handler is None


def test_nickname_does_not_treat_unbind_as_command():
    conn = _FakeConn('{"intent":"unclear","nickname":""}')
    session, said = _guided_session(conn, "nickname", VoiceActivationSession.ASK_NICKNAME)
    posts = []

    async def _post(path, _payload):
        posts.append(path)

    session._post = _post
    asyncio.run(session.handle_text("解绑"))
    assert posts == []
    assert conn.calls


def test_retry_negation_does_not_retry():
    conn = _FakeConn('{"intent":"unclear","rebind":false}')
    session = VoiceActivationSession(conn, stage="skills")
    session.state = session.RETRY_SKILLS
    said = []
    bound = []

    async def _say(text):
        said.append(text)

    async def _bind():
        bound.append(True)

    session._say = _say
    session._bind_skills = _bind
    asyncio.run(session._on_retry_skills("不要重试"))
    assert bound == []
    assert conn.calls
    assert any("稍后再说" in text for text in said)
    assert asyncio.run(resolve_skill_retry(_FakeConn('{"intent":"skip","rebind":false}'), "稍后再说")) == ("skip", False)


def test_auth_question_does_not_skip():
    conn = _FakeConn('{"intent":"unclear"}')
    session = VoiceActivationSession(conn, stage="skills")
    session.state = session.ASK_AUTH_CODE
    session.auth_label = "瑞幸咖啡"
    session.auth_task_id = "t1"
    said = []
    cancelled = []

    async def _say(text):
        said.append(text)

    async def _cancel():
        cancelled.append(True)

    session._say = _say
    session._cancel_auth_task = _cancel
    asyncio.run(session._on_auth_code("能不跳过吗"))
    assert cancelled == []
    assert conn.calls
    assert any("验证码" in text for text in said)

    skipped = _FakeConn('{"intent":"skip"}')
    assert asyncio.run(resolve_auth_reply(skipped, "跳过")) == ("skip", None)
    assert skipped.calls
    coded = _FakeConn('{"intent":"skip"}')
    assert asyncio.run(resolve_auth_reply(coded, "327124")) == ("code", "327124")
    assert coded.calls == []
    mixed = _FakeConn('{"intent":"code"}')
    assert asyncio.run(resolve_auth_reply(mixed, "验证码是327124")) == ("code", "327124")
    assert mixed.calls


def test_did_not_hear_repeats_the_current_question():
    conn = _FakeConn('{"intent":"repeat","nickname":""}')
    session = VoiceActivationSession(conn, stage="nickname")
    session.state = session.ASK_NICKNAME
    said = []

    async def _say(text):
        said.append(text)

    async def _send(_text):
        return None

    session._say = _say
    session._send_recognized_text = _send
    asyncio.run(session.handle_text("没听清"))
    assert session.state == session.ASK_NICKNAME
    assert session.nickname is None
    assert len(said) == 1 and "给我起个名字吧" in said[0] and "比如" in said[0]
    assert conn.calls

    said.clear()
    session.conn = _FakeConn('{"intent":"repeat","value":""}')
    session.phone = "13800138000"
    session.state = session.CONFIRM_PHONE
    asyncio.run(session.handle_text("你再说一遍"))
    assert session.state == session.CONFIRM_PHONE
    assert session.phone == "13800138000"
    assert any("1，3，8" in text for text in said)

    said.clear()
    session.conn = _FakeConn('{"intent":"decline","value":""}')
    asyncio.run(session.handle_text("重说"))
    assert session.state == session.ASK_PHONE
    assert any("重新" in text for text in said)


def test_confirm_intent_asks_the_model():
    local = _FakeConn('{"intent":"accept","value":""}')
    assert asyncio.run(confirm_intent(local, "没错", "助手昵称是不是豆豆")) == "accept"
    assert local.calls
    asked = _FakeConn('{"intent":"decline","value":""}')
    assert asyncio.run(confirm_intent(asked, "不对", "助手昵称是不是豆豆")) == "decline"
    assert asked.calls
    failed = _FakeConn(RuntimeError("down"))
    assert asyncio.run(confirm_intent(failed, "必须设置吗", "助手昵称是不是豆豆")) == "unclear"


def test_supplement_and_menu():
    assert clean_supplement("  说话温柔一点。 ") == "说话温柔一点"
    menu = persona_menu(TEMPLATES)
    assert menu.startswith("接下来选一个性格。一，可爱女生，也就是现在的我，不换也可以。二，甜美小源。")
    assert "四，霸道总裁" in menu
    assert "五，英语老师" in menu


def test_prompt_connects_asr_as_prompt_ends():
    """开场打招呼和报手机号都走同一条「播完再连 ASR」路径。"""
    order = []

    class _ASR:
        async def ensure_connected(self, conn):
            order.append("connect")

        def finish_prompt_guard(self):
            order.append("listen")

    class _Conn:
        def __init__(self):
            self.asr = _ASR()
            self.logger = _FakeLogger()
            self.client_is_speaking = False

    session = VoiceActivationSession(_Conn(), stage="bind")

    async def _say(text):
        order.append(text)

    session._say = _say

    async def _run():
        await session.start()
        await session._asr_ready_task
        session._idle_task.cancel()
        try:
            await session._idle_task
        except asyncio.CancelledError:
            pass

    asyncio.run(_run())
    assert order == ["你好，我是 X-Atom，新一代物理AI智能体，让AI走进现实。第一次见面，我该怎么称呼您呢？", "connect", "listen"]

    order.clear()

    async def _phone():
        await session._start_phone()
        await session._asr_ready_task

    asyncio.run(_phone())
    assert order == ["好的，请说出您的手机号码，一共十一位。", "connect", "listen"]


def test_silence_packet_only_after_audio_gap():
    from core.providers.asr import doubao_stream

    sent = []
    provider = doubao_stream.ASRProvider(
        {"appid": "1", "access_token": "token", "sample_rate": 16000},
        True,
    )
    ws = object()
    provider.asr_ws = ws
    provider._is_stopping = False
    provider._last_audio_at = 0
    provider._silence_keepalive_logged = False

    async def _send(_ws, frame, remember=True):
        sent.append(frame)
        provider.asr_ws = None

    provider._send_pcm = _send
    original_sleep = doubao_stream.asyncio.sleep

    async def _fast_sleep(_seconds):
        return None

    async def _run():
        doubao_stream.asyncio.sleep = _fast_sleep
        try:
            await provider._silence_before_packet_timeout(ws)
        finally:
            doubao_stream.asyncio.sleep = original_sleep

    asyncio.run(_run())
    assert len(sent) == 1
    assert len(sent[0]) == 6400


def test_long_silence_stops_asr_then_prompts_sleep():
    order = []

    class _ASR:
        def stop_ws_connection(self):
            order.append("stop")

    class _Conn:
        def __init__(self):
            self.asr = _ASR()
            self.logger = _FakeLogger()
            self.client_is_speaking = False
            self.close_after_chat = False
            self.vad_last_voice_time = 0
            self.config = {"close_connection_no_voice_time": 1}
            self.voice_activation_handler = None

    session = VoiceActivationSession(_Conn(), stage="bind")
    session.conn.voice_activation_handler = session

    async def _say(text):
        order.append(text)

    session._say = _say

    async def _run():
        session._start_idle_watch()
        await asyncio.wait_for(session._idle_task, timeout=3)

    asyncio.run(_run())
    assert order[0] == "stop"
    assert "休息" in order[1]
    assert session.conn.close_after_chat is True


def test_first_skill_skip_is_spoken_later_failure_is_silent():
    said = []
    posts = []

    class _Conn:
        def __init__(self):
            self.logger = _FakeLogger()
            self.headers = {"device-id": "aa:bb"}
            self.voice_onboarding = "skills"
            self.voice_activation_handler = None
            self.skills_pending = False

    conn = _Conn()
    conn.llm = _FakeConn('{"intent":"skip","rebind":false}')
    session = VoiceActivationSession(conn, stage="skills")
    conn.voice_activation_handler = session

    async def _post(path, payload):
        posts.append(path)
        if path.endswith("/skills"):
            raise RuntimeError("API返回错误: 技能服务暂不可用")

    async def _say(text):
        said.append(text)

    session._post = _post
    session._say = _say

    async def _first():
        await session._bind_skills()
        await session._on_retry_skills("稍后再说")

    asyncio.run(_first())
    assert any("稍后再说" in text for text in said)
    assert "/device/voice-activation/skills/defer" in posts
    assert any("绑定技能" in text for text in said)

    said.clear()
    conn.voice_onboarding = "skills_quiet"
    conn.voice_activation_handler = session
    conn.skills_pending = False

    async def _later():
        await session._bind_skills()

    asyncio.run(_later())
    assert said == []
    assert conn.voice_activation_handler is None
    assert conn.skills_pending is True
    assert conn.voice_onboarding is None


def test_user_asked_skill_bind_announces_failure_during_quiet_retry():
    said = []

    class _Conn:
        def __init__(self):
            self.logger = _FakeLogger()
            self.headers = {"device-id": "aa:bb"}
            self.voice_onboarding = "skills_quiet"
            self.voice_activation_handler = None
            self.skills_pending = False
            self.speak_skill_failure = False
            self.config = {}

    conn = _Conn()
    conn.llm = _FakeConn('{"intent":"bind"}')
    session = VoiceActivationSession(conn, stage="skills")
    conn.voice_activation_handler = session
    started = asyncio.Event()
    release = asyncio.Event()

    async def _post(path, payload):
        started.set()
        await release.wait()
        raise RuntimeError("API返回错误: 技能绑定失败")

    async def _say(text):
        said.append(text)

    async def _send_recognized_text(text):
        return None

    session._post = _post
    session._say = _say
    session._send_recognized_text = _send_recognized_text

    async def _run():
        task = asyncio.create_task(session._bind_skills())
        await started.wait()
        await session.handle_text("绑定技能。")
        release.set()
        await task

    asyncio.run(_run())
    assert any("开始绑定技能" in text for text in said)
    assert any("技能绑定失败" in text for text in said)
    assert conn.voice_activation_handler is session


def _skill_conn(onboarding="skills"):
    class _Conn:
        def __init__(self):
            self.logger = _FakeLogger()
            self.headers = {"device-id": "aa:bb"}
            self.voice_onboarding = onboarding
            self.voice_activation_handler = None
            self.skills_pending = False
            self.config = {}

    return _Conn()


def test_later_skill_bind_skips_authorization():
    said = []
    posts = []
    conn = _skill_conn("skills_quiet")
    session = VoiceActivationSession(conn, stage="skills", include_auth=False)
    conn.voice_activation_handler = session

    async def _post(path, payload):
        posts.append(path)

    async def _say(text):
        said.append(text)

    session._post = _post
    session._say = _say

    asyncio.run(session._bind_skills())
    assert posts == [
        "/device/voice-activation/skills",
        "/device/voice-activation/skills/complete",
    ]
    assert said == ["通用技能已绑定。开通瑞幸可以说绑定技能。"]
    assert conn.voice_activation_handler is None
    assert conn.voice_onboarding is None


def test_first_skill_bind_starts_authorization():
    said = []
    posts = []
    auth_started = []
    conn = _skill_conn("skills")
    session = VoiceActivationSession(conn, stage="skills", include_auth=True, ask_auth_consent=True)
    conn.voice_activation_handler = session

    async def _post(path, payload):
        posts.append(path)

    async def _say(text):
        said.append(text)

    async def _run_next_auth():
        auth_started.append(True)

    session._post = _post
    session._say = _say
    session._run_next_auth = _run_next_auth

    asyncio.run(session._bind_skills())
    assert posts == ["/device/voice-activation/skills"]
    assert auth_started == []
    assert session.state == session.ASK_AUTH_CONSENT
    assert any("你想先开通哪项" in text for text in said)
    assert conn.voice_activation_handler is session


def test_user_request_during_quiet_bind_starts_authorization():
    said = []
    auth_started = []
    conn = _skill_conn("skills_quiet")
    conn.llm = _FakeConn('{"intent":"bind"}')
    session = VoiceActivationSession(conn, stage="skills", include_auth=False)
    conn.voice_activation_handler = session
    started = asyncio.Event()
    release = asyncio.Event()

    async def _post(path, payload):
        started.set()
        await release.wait()

    async def _say(text):
        said.append(text)

    async def _send_recognized_text(text):
        return None

    async def _run_next_auth():
        auth_started.append(True)

    session._post = _post
    session._say = _say
    session._send_recognized_text = _send_recognized_text
    session._run_next_auth = _run_next_auth

    async def _run():
        task = asyncio.create_task(session._bind_skills())
        await started.wait()
        await session.handle_text("绑定技能。")
        release.set()
        await task

    asyncio.run(_run())
    assert auth_started == []
    assert session.ask_auth_consent is True
    assert session.state == session.ASK_AUTH_CONSENT
    assert any("你想先开通哪项" in text for text in said)


def test_bound_auth_skill_is_skipped_unless_rebind():
    said = []
    payloads = []
    conn = _skill_conn()
    session = VoiceActivationSession(conn, stage="skills", include_auth=True)
    session.auth_queue = [("luckin", "瑞幸咖啡"), ("didi", "滴滴出行")]

    async def _post(path, payload):
        payloads.append(payload)
        service = payload.get("service")
        if service == "luckin":
            return {"status": "already_bound", "service": "luckin"}
        return {"status": "waiting_code", "service": "didi", "taskId": "t2"}

    async def _say(text):
        said.append(text)

    async def _handle_auth_result(result):
        said.append("handle:" + str((result or {}).get("status")))

    session._post = _post
    session._say = _say
    session._handle_auth_result = _handle_auth_result

    asyncio.run(session._run_next_auth())
    assert payloads[0]["rebind"] is False
    assert "瑞幸咖啡已经开通。" in said
    assert not any(text.startswith("正在开通瑞幸咖啡") for text in said)
    assert not any("滴滴" in text for text in said)
    assert "handle:waiting_code" not in said
    assert len([p for p in payloads if "service" in p]) == 1

    said.clear()
    payloads.clear()
    session.rebind_auth = True
    session.auth_queue = [("luckin", "瑞幸咖啡")]

    async def _post_rebind(path, payload):
        payloads.append(payload)
        return {"status": "waiting_code", "service": "luckin", "taskId": "t3"}

    session._post = _post_rebind
    asyncio.run(session._run_next_auth())
    assert payloads[0]["rebind"] is True
    assert any(text.startswith("接下来开通瑞幸咖啡。") for text in said)
    assert "瑞幸咖啡已经开通。" not in said


def test_submitted_code_does_not_repeat_prompt_and_announces_success():
    import core.handle.voice_activation as voice_activation

    said = []
    conn = _skill_conn()
    session = VoiceActivationSession(conn, stage="skills")
    session.auth_label = "瑞幸咖啡"
    session.auth_task_id = "t1"
    session.state = session.ASK_AUTH_CODE
    replies = [
        {"status": "pending", "taskId": "t1"},
        {"status": "waiting_code", "taskId": "t1", "message": "已向手机发送验证码"},
        {"status": "done", "taskId": "t1"},
    ]

    async def _post(path, payload):
        return replies.pop(0)

    async def _say(text):
        said.append(text)

    async def _run_next_auth():
        return None

    session._post = _post
    session._say = _say
    session._run_next_auth = _run_next_auth
    original_sleep = voice_activation.asyncio.sleep

    async def _sleep(_seconds):
        return None

    voice_activation.asyncio.sleep = _sleep
    try:
        asyncio.run(session._on_auth_code("327124"))
    finally:
        voice_activation.asyncio.sleep = original_sleep

    spoken = "".join(said)
    assert "请说出瑞幸咖啡短信里的验证码" not in spoken
    assert "验证码已提交，正在登录。" in spoken
    assert "瑞幸咖啡已开通。" in spoken
    assert replies == []


def _auth_poll_session(reply):
    """只跑 _poll_auth 的会话：post 只回状态，say / wait / next 都记顺序。"""
    import core.handle.voice_activation as voice_activation

    conn = _skill_conn("skills")
    session = VoiceActivationSession(conn, stage="skills", include_auth=True)
    session.auth_label = "瑞幸咖啡"
    session.auth_task_id = "t1"
    order = []
    polls = []

    async def _post(path, payload):
        if path.endswith("/auth/status"):
            polls.append(path)
        return reply

    async def _say(text):
        order.append(("say", text))

    async def _wait_spoken():
        order.append(("wait", ""))

    async def _run_next_auth():
        order.append(("next", ""))

    session._post = _post
    session._say = _say
    session._wait_spoken = _wait_spoken
    session._run_next_auth = _run_next_auth
    return session, voice_activation, order, polls


def _run_poll(session, voice_activation, after_code):
    original_sleep = voice_activation.asyncio.sleep

    async def _sleep(_seconds):
        return None

    voice_activation.asyncio.sleep = _sleep
    try:
        asyncio.run(session._poll_auth(after_code=after_code))
    finally:
        voice_activation.asyncio.sleep = original_sleep


def test_code_wait_timeout_announces_failure_before_next_auth():
    """提交验证码后一直没结果：先播报开通失败并等它说完，再切下一项。"""
    session, voice_activation, order, polls = _auth_poll_session(
        {"status": "pending", "taskId": "t1"}
    )
    _run_poll(session, voice_activation, after_code=True)

    assert [text for kind, text in order if kind == "say"] == [
        "瑞幸咖啡暂时没能开通，没有收到授权结果。"
    ]
    assert "瑞幸咖啡" in session.auth_failed
    assert [kind for kind, _ in order] == ["say", "wait", "next"]
    # 15 秒 / 1.5 秒 = 10 次查询，不再干等 90 秒
    assert len(polls) == 10


def test_automation_without_code_keeps_the_longer_wait():
    """没有验证码环节的自动化登录仍按 90 秒等，别跟着缩短。"""
    session, voice_activation, _order, polls = _auth_poll_session(
        {"status": "pending", "taskId": "t1"}
    )
    _run_poll(session, voice_activation, after_code=False)
    assert len(polls) == 60


def test_failed_auth_waits_for_prompt_before_next_auth():
    """服务端明确返回失败时，也要等失败提示播完再开下一项。"""
    conn = _skill_conn("skills")
    session = VoiceActivationSession(conn, stage="skills", include_auth=True)
    session.auth_label = "瑞幸咖啡"
    order = []

    async def _say(text):
        order.append(("say", text))

    async def _wait_spoken():
        order.append(("wait", ""))

    async def _run_next_auth():
        order.append(("next", ""))

    session._say = _say
    session._wait_spoken = _wait_spoken
    session._run_next_auth = _run_next_auth

    asyncio.run(session._handle_auth_result({"status": "failed", "message": "未收到短信"}))
    assert order == [
        ("say", "瑞幸咖啡暂时没能开通，请确认这个账号是否在瑞幸小程序下过单。"),
        ("wait", ""),
        ("next", ""),
    ]
    assert session.auth_failed == ["瑞幸咖啡"]


def test_short_definite_text_is_committed():
    from core.providers.asr.doubao_stream import should_commit_definite

    assert should_commit_definite("对。", False, False, 8) is True
    assert should_commit_definite("", False, False, 40) is False
    assert should_commit_definite("对", True, False, 20) is False
    assert should_commit_definite("对", True, True, 3) is True


def test_mimo_asr_receives_audio_artifacts():
    import inspect

    from core.providers.asr.mimo import ASRProvider

    params = list(inspect.signature(ASRProvider.speech_to_text).parameters)
    assert params[:4] == ["self", "opus_data", "session_id", "artifacts"]


def test_confirm_reply_interrupts_playback():
    import core.handle.abortHandle as abort_mod

    dispatched = []
    aborted = []

    class _Queues:
        def __init__(self, size):
            self._size = size

        def empty(self):
            return self._size == 0

    class _Conn:
        def __init__(self):
            self.logger = _FakeLogger()
            self.config = {}
            self.headers = {"device-id": "aa:bb"}
            self.client_is_speaking = True
            self.tts = type("T", (), {"tts_text_queue": _Queues(1), "tts_audio_queue": _Queues(0)})()

    conn = _Conn()
    session = VoiceActivationSession(conn, stage="role")
    session.state = session.CONFIRM_OWNER
    session.owner_title = "意为"

    async def _abort(target):
        aborted.append(True)
        target.client_is_speaking = False

    async def _send(_text):
        return None

    async def _dispatch(text):
        dispatched.append(text)

    original = abort_mod.handleAbortMessage
    abort_mod.handleAbortMessage = _abort
    session._send_recognized_text = _send
    session._dispatch = _dispatch
    try:
        asyncio.run(session.handle_text("对。"))
    finally:
        abort_mod.handleAbortMessage = original

    assert aborted == [True]
    assert dispatched == ["对。"]
    assert conn.client_is_speaking is False


def test_role_bind_announces_success_before_skills():
    order = []

    class _Conn:
        def __init__(self):
            self.logger = _FakeLogger()
            self.headers = {"device-id": "aa:bb"}

        async def refresh_agent_prompt(self):
            order.append("refresh")

    session = VoiceActivationSession(_Conn(), stage="role")
    session.owner_title = "意为"
    session.persona_name = "可爱女生"

    async def _post(_path, _payload):
        order.append("save")

    async def _say(text):
        order.append(text)

    async def _wait():
        order.append("wait")

    async def _bind():
        order.append("bind")

    session._post = _post
    session._say = _say
    session._wait_spoken = _wait
    session._bind_skills = _bind
    asyncio.run(session._save_role(""))
    assert order == [
        "save",
        "refresh",
        "角色设好了。",
        "wait",
        "接下来绑定技能。",
        "wait",
        "bind",
    ]


def _speaking_conn(provider):
    import threading

    class _Conn:
        client_listen_mode = "auto"
        client_have_voice = False
        client_voice_stop = False
        client_is_speaking = True
        client_aec = False
        voice_activation_handler = None
        asr_audio = []
        stop_event = threading.Event()

        def __init__(self):
            self.asr = provider

    return _Conn()


def test_barge_in_uploads_preroll_without_waiting_for_send():
    """播放中打断要带上前面几帧，而且不能等网络发完才收下一帧。"""
    from core.providers.asr.doubao_stream import ASRProvider, _BARGE_IN_FRAMES

    provider = ASRProvider({}, True)
    conn = _speaking_conn(provider)
    provider.asr_ws = object()
    provider.is_processing = True
    sent = []
    release = asyncio.Event()

    async def _slow_send(_ws, frame, remember=True):
        sent.append(frame)
        await release.wait()

    provider._send_pcm = _slow_send

    async def _run():
        import core.handle.abortHandle as abort_mod

        aborted = []

        async def _abort(_conn):
            aborted.append(True)

        original = abort_mod.handleAbortMessage
        abort_mod.handleAbortMessage = _abort
        try:
            for index in range(_BARGE_IN_FRAMES - 1):
                await provider.receive_audio(conn, bytes([index]), True)
            assert provider._unsent == []
            assert provider._upload_task is None
            await asyncio.wait_for(
                provider.receive_audio(conn, bytes([_BARGE_IN_FRAMES]), True),
                timeout=0.5,
            )
            await asyncio.sleep(0)
            assert len(provider._barge_preroll) == 0
            assert provider._barge_in is True
            assert aborted == [True]
            assert bytes([_BARGE_IN_FRAMES]) in provider._unsent or bytes([_BARGE_IN_FRAMES]) in sent
            assert len(provider._unsent) + len(sent) == _BARGE_IN_FRAMES
            await asyncio.wait_for(
                provider.receive_audio(conn, b"\x06", True),
                timeout=0.5,
            )
            assert b"\x06" in provider._unsent
        finally:
            abort_mod.handleAbortMessage = original
            release.set()
            provider._is_stopping = True
            provider._unsent = []
            provider._cancel_barge_close()
            task = provider._upload_task
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    asyncio.run(_run())


def test_realtime_keeps_the_utterance_while_stopping_playback():
    """实时模式播放中不能丢麦。第一句就要上送，并在持续人声时停播。"""
    from core.providers.asr.doubao_stream import ASRProvider, _BARGE_IN_FRAMES

    provider = ASRProvider({}, True)
    conn = _speaking_conn(provider)
    conn.client_listen_mode = "realtime"
    provider.asr_ws = object()
    provider.is_processing = True
    sent = []

    async def _send(_ws, frame, remember=True):
        sent.append(frame)

    provider._send_pcm = _send

    async def _run():
        import core.handle.abortHandle as abort_mod

        aborted = []

        async def _abort(_conn):
            aborted.append(True)

        original = abort_mod.handleAbortMessage
        abort_mod.handleAbortMessage = _abort
        try:
            frames = [bytes([index + 1]) for index in range(_BARGE_IN_FRAMES + 3)]
            for frame in frames:
                await provider.receive_audio(conn, frame, True)
            await asyncio.sleep(0)
            assert provider._barge_close_task is None
            assert aborted == [True]
            uploaded = list(sent) + list(provider._unsent)
            for frame in frames:
                assert frame in uploaded
        finally:
            abort_mod.handleAbortMessage = original
            provider._is_stopping = True
            provider._cancel_barge_close()
            task = provider._upload_task
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    asyncio.run(_run())


def test_barge_in_sends_silence_when_the_mic_goes_quiet():
    """打断后麦停了也要补静音，不能干等下一句或 6 秒保活才识别。"""
    from core.providers.asr.doubao_stream import ASRProvider, _BARGE_IN_FRAMES

    provider = ASRProvider({}, True)
    provider._barge_quiet_seconds = 0.05
    provider._barge_gap_seconds = 0.05
    conn = _speaking_conn(provider)
    provider.asr_ws = object()
    provider.is_processing = True
    sent = []

    async def _send(_ws, frame, remember=True):
        sent.append(frame)

    provider._send_pcm = _send

    async def _run():
        import core.handle.abortHandle as abort_mod

        async def _abort(_conn):
            return None

        original = abort_mod.handleAbortMessage
        abort_mod.handleAbortMessage = _abort
        try:
            for index in range(_BARGE_IN_FRAMES):
                await provider.receive_audio(conn, bytes([index + 1]), True)
            await asyncio.sleep(0.2)
            silence = b"\x00" * int(provider.rate * 2 * 0.2)
            assert provider._barge_silence_sent is True
            assert silence in sent or silence in provider._unsent
        finally:
            abort_mod.handleAbortMessage = original
            provider._is_stopping = True
            provider._cancel_barge_close()
            task = provider._upload_task
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    asyncio.run(_run())


def test_reconnect_flush_does_not_block_the_mic_thread():
    from core.providers.asr.doubao_stream import ASRProvider, _BARGE_IN_FRAMES

    provider = ASRProvider({}, True)
    conn = _speaking_conn(provider)
    started = asyncio.Event()
    release = asyncio.Event()

    async def _slow_open(_conn, flush_cache=True):
        started.set()
        await release.wait()
        return False

    provider._open_session = _slow_open

    async def _run():
        import core.handle.abortHandle as abort_mod

        async def _abort(_conn):
            return None

        original = abort_mod.handleAbortMessage
        abort_mod.handleAbortMessage = _abort
        try:
            for index in range(_BARGE_IN_FRAMES):
                await asyncio.wait_for(
                    provider.receive_audio(conn, bytes([index]), True),
                    timeout=0.5,
                )
            await asyncio.wait_for(started.wait(), timeout=0.5)
            assert provider._session_alive() is False
            assert len(provider._unsent) == _BARGE_IN_FRAMES
        finally:
            abort_mod.handleAbortMessage = original
            provider._is_stopping = True
            provider._want_connect = False
            provider._unsent = []
            provider._cancel_barge_close()
            release.set()
            task = provider._upload_task
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    asyncio.run(_run())


def test_phone_prompt_is_not_treated_as_barge_in():
    from core.providers.asr.doubao_stream import ASRProvider, _BARGE_IN_FRAMES

    provider = ASRProvider({}, True)
    conn = _speaking_conn(provider)

    class _Handler:
        def _allow_barge_in(self):
            return False

    conn.voice_activation_handler = _Handler()

    async def _run():
        for index in range(_BARGE_IN_FRAMES + 2):
            await provider.receive_audio(conn, bytes([index]), True)
        assert provider._unsent == []
        assert provider._barge_in is False
        assert provider._barge_abort_sent is False
        assert provider._upload_task is None

    asyncio.run(_run())


def test_all_voice_onboarding_stages_disable_barge_in():
    session = VoiceActivationSession.__new__(VoiceActivationSession)
    for state in (
        VoiceActivationSession.GREET,
        VoiceActivationSession.CONFIRM_GREET,
        VoiceActivationSession.ASK_PHONE,
        VoiceActivationSession.CONFIRM_PHONE,
        VoiceActivationSession.ASK_CODE,
        VoiceActivationSession.ASK_NICKNAME,
        VoiceActivationSession.CONFIRM_NICKNAME,
        VoiceActivationSession.ASK_AUTH_CONSENT,
        VoiceActivationSession.ASK_PERSONA,
        VoiceActivationSession.CONFIRM_PERSONA,
        VoiceActivationSession.ASK_SUPPLEMENT,
        VoiceActivationSession.CONFIRM_SUPPLEMENT,
        VoiceActivationSession.RETRY_SKILLS,
        VoiceActivationSession.ASK_AUTH_CODE,
        VoiceActivationSession.ASK_AUTH_OAUTH,
    ):
        session.state = state
        assert session._allow_barge_in() is False


def test_external_abort_is_blocked_during_voice_onboarding():
    from core.handle.abortHandle import isBargeInAllowed

    class _Handler:
        def _allow_barge_in(self):
            return False

    conn = type("Conn", (), {"voice_activation_handler": _Handler()})()
    assert isBargeInAllowed(conn) is False

    conn.voice_activation_handler = None
    assert isBargeInAllowed(conn) is True


def test_aborted_tts_audio_is_not_queued():
    import queue

    from core.providers.tts.base import TTSProviderBase

    class _Conn:
        client_abort = True
        tts_epoch = 1

    class _Player(TTSProviderBase):
        async def text_to_speak(self, text, output_file):
            return None

    player = _Player.__new__(_Player)
    player.conn = _Conn()
    player.tts_audio_queue = queue.Queue()
    player._tts_epoch = 0
    player.handle_opus(b"old")
    assert player.tts_audio_queue.empty()
    player.conn.client_abort = False
    player.handle_opus(b"late")
    assert player.tts_audio_queue.empty()
    player._tts_epoch = 1
    player.handle_opus(b"new")
    assert player.tts_audio_queue.get_nowait()[1] == b"new"


def test_get_owner_title_prefers_dedicated_field_and_falls_back_to_prompt():
    from core.utils.util import get_owner_title

    assert get_owner_title({"owner_title": "张总", "prompt": "请称呼用户为「旧称呼」"}) == "张总"
    assert get_owner_title({"owner_title": "  老板  "}) == "老板"
    assert get_owner_title({"prompt": "设定\n[主人称呼]\n请称呼用户为「李女士」。"}) == "李女士"
    assert get_owner_title({}) is None
    assert get_owner_title(None) is None
