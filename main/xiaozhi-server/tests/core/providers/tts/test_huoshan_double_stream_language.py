"""豆包语音合成 2.0 双向流在德语角色下写入 explicit_language。"""
import json

from core.providers.tts.huoshan_double_stream import TTSProvider


def _provider(**extra):
    config = {
        "appid": "app",
        "access_token": "token",
        "resource_id": "seed-tts-2.0",
        "ws_url": "ws://127.0.0.1:1/tts",
        "speaker": "zh_female_xiaohe_uranus_bigtts",
    }
    config.update(extra)
    return TTSProvider(config, True)


def _additions(provider, speaker=None):
    payload = json.loads(
        provider.get_payload_bytes(
            event=100,
            text="Guten Tag",
            speaker=speaker or provider.voice,
        )
    )
    return json.loads(payload["req_params"]["additions"])


def test_german_language_sets_explicit_language_on_seed_tts_2():
    additions = _additions(
        _provider(language="德语", private_voice="de_female_bv081_uranus_bigtts")
    )
    assert additions["explicit_language"] == "de"
    assert additions["post_process"]["pitch"] == 0


def test_german_aliases_and_bare_voice_prefix():
    assert _additions(_provider(language="German"))["explicit_language"] == "de"
    assert _additions(_provider(language="de-DE"))["explicit_language"] == "de"
    bare = _provider(speaker="de_male_sven_uranus_bigtts")
    assert bare.language in (None, "")
    assert _additions(bare)["explicit_language"] == "de"


def test_chinese_language_does_not_force_explicit_language():
    additions = _additions(_provider(language="普通话"))
    assert "explicit_language" not in additions


def test_german_voice_forces_german_even_if_language_is_chinese():
    additions = _additions(
        _provider(language="普通话", private_voice="de_female_bv081_uranus_bigtts")
    )
    assert additions["explicit_language"] == "de"


def test_tts_1_does_not_inject_german_language():
    additions = _additions(
        _provider(
            resource_id="volc.service_type.10029",
            language="德语",
            speaker="zh_female_wanwanxiaohe_moon_bigtts",
        )
    )
    assert "explicit_language" not in additions
