from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from config import voice_activation_flow as flow
from core.handle import voice_activation as voice


@pytest.fixture
def configure(monkeypatch):
    def create(settings, stage="bind", server=None):
        monkeypatch.setattr(flow, "flow_settings", lambda: settings)
        flow.load_flow.cache_clear()
        conn = SimpleNamespace(
            config={}, headers={"device-id": "aa:bb"}, logger=Mock(), server=server,
            refresh_agent_prompt=AsyncMock(),
        )
        session = voice.VoiceActivationSession(conn, stage=stage)
        session._say = AsyncMock()
        session._post = AsyncMock()
        session._wait_spoken = AsyncMock()
        session._schedule_asr_ready = Mock()
        session._start_idle_watch = Mock()
        session._send_recognized_text = AsyncMock()
        conn.voice_activation_handler = session
        return session

    yield create
    flow.load_flow.cache_clear()


def step(before, **overrides):
    return {
        "before": before,
        "speech": {"ask": "请说出您的语言。"},
        "prompts": {"answer": "普通话用 zh-CN，英语用 en-US。"},
        "answer_schema": {"type": "string", "enum": ["zh-CN", "en-US"]},
        **overrides,
    }


def preference_api():
    return {
        "method": "POST",
        "path": "/device/preferences",
        "request": {
            "query": {},
            "body": {"macAddress": "${device_id}", "language": "${steps.language.answer}"},
        },
        "request_schema": {
            "type": "object",
            "additionalProperties": False,
            "required": ["query", "body"],
            "properties": {
                "query": {"type": "object", "properties": {}, "additionalProperties": False},
                "body": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["macAddress", "language"],
                    "properties": {
                        "macAddress": {"type": "string"},
                        "language": {"enum": ["zh-CN", "en-US"]},
                    },
                },
            },
        },
        "response_schema": {
            "type": "object",
            "required": ["saved"],
            "additionalProperties": False,
            "properties": {"saved": {"const": True}},
        },
    }


async def test_custom_steps_in_order_and_validate_answers_and_api(monkeypatch, configure):
    session = configure({
        "custom_steps": {
            "language": step("greeting"),
            "save_preference": step(
                "greeting",
                speech={"ask": "确认保存吗？", "api_failed": "刚才没存上，请再确认。"},
                prompts={"answer": "同意时用布尔值 true。"},
                answer_schema={"const": True},
                api=preference_api(),
            ),
        },
    })
    model = AsyncMock(side_effect=[
        {"intent": "answer", "answer": "不支持的语言"},
        {"intent": "answer", "answer": "zh-CN"},
        {"intent": "answer", "answer": True},
        {"intent": "answer", "answer": True},
    ])
    monkeypatch.setattr(voice, "_ask_llm_json", model)
    session._call_configured_api = AsyncMock(side_effect=[{"saved": False}, {"saved": True}])

    await session.start()
    session._say.assert_awaited_with("请说出您的语言。")
    await session.handle_text("不支持的语言")
    assert session.state == session.CUSTOM_STEP
    session._call_configured_api.assert_not_awaited()
    await session.handle_text("普通话")
    session._say.assert_awaited_with("确认保存吗？")
    await session.handle_text("保存")
    assert session.state == session.CUSTOM_STEP
    session._say.assert_awaited_with("刚才没存上，请再确认。")
    await session.handle_text("保存")
    assert session.state == session.GREET
    api, kwargs = session._call_configured_api.await_args.args
    assert api.path == "/device/preferences"
    assert kwargs == {"params": {}, "json": {"macAddress": "aa:bb", "language": "zh-CN"}}
    assert session._call_configured_api.await_count == 2


async def test_configured_skip_does_not_submit_and_restores_the_next_step(configure):
    server = SimpleNamespace()
    settings = {
        "skippable": {"greeting": True},
        "custom_steps": {
            "optional": step("phone", skippable=True, api=preference_api()),
            "language": step("phone"),
        },
    }
    session = configure(settings, server=server)
    session._call_configured_api = AsyncMock()
    await session.start()
    await session.handle_text("跳过")
    assert session.state == session.CUSTOM_STEP
    await session.handle_text("跳过")
    session._call_configured_api.assert_not_awaited()
    assert session._current_configured_step().id == "language"
    await session.give_up_and_sleep()

    resumed = configure(settings, server=server)
    await resumed.start()
    assert resumed._current_configured_step().id == "language"
    await resumed.handle_text("跳过")
    assert resumed._current_configured_step().id == "language"


async def test_optional_persona_uses_current_and_required_supplement_stays_open(configure, monkeypatch):
    session = configure({"skippable": {"persona": True, "supplement": False}}, stage="role")
    session._post.return_value = ["当前性格", "另一种性格"]
    monkeypatch.setattr(voice, "_ask_llm_json", AsyncMock(return_value={"action": "end"}))
    await session.start()
    await session.handle_text("跳过")
    assert session.persona_name == "当前性格"
    assert session.state == session.ASK_SUPPLEMENT
    await session.handle_text("没有了")
    assert session.state == session.ASK_SUPPLEMENT
    assert session._post.await_count == 1


async def test_skipping_skills_before_binding_records_backend_defer(configure):
    session = configure({"skippable": {"skills": True}}, stage="skills")
    session._reboot_after_general = True
    session.conn.voice_onboarding = "skills"
    await session.start()
    assert session.state == session.OFFER_SKILLS
    await session.handle_text("跳过")
    session._post.assert_awaited_once_with("/device/voice-activation/skills/defer", {"macAddress": "aa:bb"})
    assert session.conn.voice_activation_handler is None


async def test_completion_step_can_resume_without_rebinding_skills(configure, monkeypatch):
    server = SimpleNamespace()
    settings = {"custom_steps": {"language": step("completion")}}
    session = configure(settings, stage="skills", server=server)
    session._reboot_after_general = True
    await session._finish_skills_and_reboot("瑞幸已开通。")
    assert session.state == session.CUSTOM_STEP
    session._post.assert_not_awaited()
    session.persist_configuration_progress()
    assert voice.VoiceActivationSession.has_pending_custom_completion(server, "aa:bb")

    resumed = configure(settings, stage="skills", server=server)
    resumed._reboot_device = AsyncMock()
    monkeypatch.setattr(
        voice, "_ask_llm_json", AsyncMock(return_value={"intent": "answer", "answer": "zh-CN"})
    )
    await resumed.start()
    await resumed.handle_text("普通话")
    resumed._post.assert_awaited_once_with("/device/voice-activation/skills/complete", {"macAddress": "aa:bb"})
    resumed._reboot_device.assert_awaited_once()
    assert not voice.VoiceActivationSession.has_pending_custom_completion(server, "aa:bb")


async def test_request_schema_failure_prevents_api_call(configure, monkeypatch):
    api = preference_api()
    api["request"]["body"]["language"] = "${answer}"
    session = configure({
        "custom_steps": {
            "language": step("greeting", answer_schema={"type": "string"}, api=api),
        },
    })
    session._call_configured_api = AsyncMock()
    monkeypatch.setattr(
        voice, "_ask_llm_json", AsyncMock(return_value={"intent": "answer", "answer": "fr-FR"})
    )
    await session.start()
    await session.handle_text("法语")
    assert session.state == session.CUSTOM_STEP
    session._call_configured_api.assert_not_awaited()


@pytest.mark.parametrize(
    "invalid", ["missing_schema", "unspecified_response", "absolute_url", "unstated_request_fields"]
)
def test_reject_invalid_interface_config(configure, invalid):
    api = preference_api()
    if invalid == "missing_schema":
        del api["response_schema"]
    elif invalid == "unspecified_response":
        api["response_schema"] = {"description": "空契约"}
    elif invalid == "absolute_url":
        api["path"] = "https://example.org/device"
    else:
        api["request_schema"]["required"] = ["body"]

    with pytest.raises(ValueError, match=r"flow.custom_steps.language"):
        configure({"custom_steps": {"language": step("greeting", api=api)}})
