import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from config import voice_activation as voice_texts
from core.handle import voice_activation as voice


class VoiceActivationFlowTest(unittest.IsolatedAsyncioTestCase):
    def make_session(self, stage="bind", server=None):
        conn = SimpleNamespace(
            config={},
            headers={"device-id": "test-device"},
            logger=Mock(),
            server=server,
        )
        session = voice.VoiceActivationSession(conn, stage=stage)
        session._say = AsyncMock()
        session._post = AsyncMock()
        session._wait_spoken = AsyncMock()
        session._schedule_phone_wait = Mock()
        return session

    async def test_local_text_overrides_reach_speech_and_llm(self):
        session = self.make_session()
        session._start_idle_watch = Mock()
        session._schedule_asr_ready = Mock()
        session._send_recognized_text = AsyncMock()
        model = AsyncMock(return_value={"intent": "answer", "title": "老周"})
        with TemporaryDirectory() as directory:
            override_path = Path(directory) / "voice_activation.yaml"
            override_path.write_text(
                "greeting:\n"
                "  speech:\n"
                "    welcome: 欢迎，请告诉我你的称呼。\n"
                "    confirm_title: 确认叫你${title}？\n"
                "  prompts:\n"
                "    extract_title: '只返回 {\"intent\":\"answer\",\"title\":\"称呼\"}'\n"
                "phone:\n"
                "  speech:\n"
                "    ask: 请说${unknown}。\n"
                "auth:\n"
                "  web:\n"
                "    speech:\n"
                "      oauth_sent: 请查看手机短信里的授权链接。\n"
                "speech:\n"
                "  greeting.welcome: 旧版开场白。\n"
                "  phone.reconnect_after_bind: 绑定后请重新连接。\n",
                encoding="utf-8",
            )
            voice_texts._load_texts.cache_clear()
            self.addCleanup(voice_texts._load_texts.cache_clear)
            with patch.object(voice_texts, "_OVERRIDE_PATH", override_path):
                with patch.object(voice, "_ask_llm_json", model):
                    await session.start()
                    session._say.assert_awaited_with("欢迎，请告诉我你的称呼。")
                    await session.handle_text("叫我老周")
                    session._say.assert_awaited_with("确认叫你老周？")
                    await session._repeat_prompt()
                    session._say.assert_awaited_with("确认叫你老周？")
                self.assertTrue(model.await_args.args[1].startswith(
                    '只返回 {"intent":"answer","title":"称呼"}',
                ))
                self.assertEqual(voice_texts.speech("phone.ask"), "请说出您的手机号码，一共十一位。")
                self.assertEqual(voice_texts.speech("auth.web.oauth_sent"), "请查看手机短信里的授权链接。")
                self.assertEqual(voice_texts.speech("sms.finish.reconnect_after_bind"), "绑定后请重新连接。")

    async def test_onboarding_progresses_from_greeting_to_reboot(self):
        session = self.make_session()
        session._start_idle_watch = Mock()
        session._schedule_asr_ready = Mock()
        session._send_recognized_text = AsyncMock()
        session._reboot_device = AsyncMock()
        session.conn.complete_voice_bind_setup = AsyncMock(return_value=True)
        session.conn.refresh_agent_prompt = AsyncMock()
        session._post.side_effect = [
            None, None, None, ["可爱女生", "霸道总裁"], None, None,
            {"status": "waiting_code", "taskId": "luckin-test"},
            {"status": "done"}, None, None,
        ]
        turns = [
            ("叫我老周", {"intent": "answer", "title": "老周"}, session.CONFIRM_GREET),
            ("对", {"intent": "accept"}, session.ASK_PHONE),
            ("我的手机号是123然后456789，13", {"intent": "phone", "phone": "12345678913"}, session.CONFIRM_PHONE),
            ("对", {"intent": "accept"}, session.ASK_CODE),
            ("验证码是123456", {"intent": "code", "slot": 1}, session.ASK_NICKNAME),
            ("你叫小七", {"intent": "answer", "nickname": "小七"}, session.CONFIRM_NICKNAME),
            ("对", {"intent": "accept"}, session.ASK_PERSONA),
            ("第二个", {"intent": "answer", "ordinal": 2}, session.CONFIRM_PERSONA),
            ("就这个", {"intent": "accept"}, session.ASK_SUPPLEMENT),
            ("说话温柔一点", {"action": "content", "text": "说话温柔一点"}, session.ASK_SUPPLEMENT),
            ("就这样吧", {"action": "end"}, session.ASK_AUTH_CONSENT),
            ("都开", {"intent": "accept", "services": ["luckin"]}, session.ASK_AUTH_CODE),
            ("123456", {"intent": "code", "slot": 1}, session.REBOOTING),
        ]
        model = AsyncMock(side_effect=[reply for _, reply, _ in turns])
        await session.start()
        with patch.object(voice, "_ask_llm_json", model):
            for utterance, _, expected_state in turns:
                await session.handle_text(utterance)
                self.assertEqual(session.state, expected_state, utterance)
        self.assertEqual(session.auth_done, ["瑞幸咖啡"])
        self.assertEqual(session.auth_skipped, [])
        role_call = session._post.await_args_list[4]
        self.assertEqual(role_call.args[1]["ownerTitle"], "老周")
        self.assertEqual(role_call.args[1]["templateName"], "霸道总裁")
        self.assertEqual(role_call.args[1]["supplement"], "说话温柔一点")
        self.assertEqual(session._post.await_args.args[0], "/device/voice-activation/skills/complete")
        session._reboot_device.assert_awaited_once()

    async def test_opening_skip_or_phone_does_not_bypass_name(self):
        session = self.make_session()
        model = AsyncMock(side_effect=[
            {"intent": "skip"}, {"intent": "phone", "phone": "13800138000"},
        ])
        with patch.object(voice, "_ask_llm_json", model):
            await session._on_greet("先跳过")
            await session._on_greet("13800138000")
        self.assertEqual(session.state, session.GREET)
        session._post.assert_not_awaited()

    async def test_first_authorization_decline_reboots_after_general_skills(self):
        session = self.make_session("skills")
        session.include_auth = True
        session.ask_auth_consent = True
        session._reboot_after_general = True
        session._reboot_device = AsyncMock()
        await session._bind_skills()
        self.assertEqual(session.state, session.ASK_AUTH_CONSENT)
        self.assertEqual(session._post.await_count, 1)
        with patch.object(voice, "_ask_llm_json", AsyncMock(side_effect=[
            {"intent": "decline"}, {"refuse": True},
        ])):
            await session._dispatch("以后再说")
        self.assertEqual([call.args[0] for call in session._post.await_args_list], [
            "/device/voice-activation/skills", "/device/voice-activation/skills/complete",
        ])
        self.assertEqual(session.state, session.REBOOTING)
        session._reboot_device.assert_awaited_once()
        spoken = session._say.await_args.args[0]
        self.assertIn("配置完毕，设备即将重启", spoken)
        self.assertNotIn("现在可以开始聊天了", spoken)

    async def test_first_general_skills_without_auth_still_reboots(self):
        session = self.make_session("skills")
        session.include_auth = False
        session._reboot_after_general = True
        session._reboot_device = AsyncMock()
        await session._bind_skills()
        self.assertEqual(session.state, session.REBOOTING)
        session._reboot_device.assert_awaited_once()
        spoken = session._say.await_args.args[0]
        self.assertIn("通用技能已绑定", spoken)
        self.assertIn("配置完毕，设备即将重启", spoken)

    async def test_unconfirmed_decline_stays_in_consent(self):
        session = self.make_session("skills")
        session.include_auth = True
        session.ask_auth_consent = True
        session._reboot_device = AsyncMock()
        await session._bind_skills()
        with patch.object(voice, "_ask_llm_json", AsyncMock(side_effect=[
            {"intent": "decline"}, {"refuse": False},
        ])):
            await session._dispatch("开通星巴克。")
        self.assertEqual(session.state, session.ASK_AUTH_CONSENT)
        session._reboot_device.assert_not_awaited()
        spoken = " ".join(call.args[0] for call in session._say.await_args_list)
        self.assertIn("你想先开通哪项", spoken)
        self.assertNotIn("现在可以开始聊天了", spoken)

    async def test_later_authorization_decline_does_not_reboot(self):
        session = self.make_session("skills")
        session.include_auth = True
        session.ask_auth_consent = True
        session._reboot_device = AsyncMock()
        await session._bind_skills()
        with patch.object(voice, "_ask_llm_json", AsyncMock(side_effect=[
            {"intent": "decline"}, {"refuse": True},
        ])):
            await session._dispatch("以后再说")
        self.assertNotEqual(session.state, session.REBOOTING)
        session._reboot_device.assert_not_awaited()
        self.assertIn("现在可以开始聊天了", session._say.await_args.args[0])

    async def test_first_authorization_cannot_choose_disabled_didi(self):
        session = self.make_session("skills")
        session.conn.voice_activation_handler = session
        session.include_auth = True
        session.ask_auth_consent = True
        await session._bind_skills()
        session._post.reset_mock()
        with patch.object(voice, "_ask_llm_json", AsyncMock(return_value={"intent": "accept", "services": ["didi"]})):
            await session._dispatch("瑞幸先不用，只开滴滴")
        session._say.assert_awaited_with("滴滴出行暂时不能开通。")
        self.assertEqual(session.state, session.ASK_AUTH_CONSENT)
        session._post.assert_not_awaited()
        self.assertEqual(session.auth_queue, [("luckin", "瑞幸咖啡")])


    async def test_active_authorization_asks_consent_like_first_onboarding(self):
        session = self.make_session("skills")
        session.include_auth = True
        session.ask_auth_consent = True
        await session._bind_skills()
        self.assertEqual(session.state, session.ASK_AUTH_CONSENT)
        self.assertEqual(session._post.await_count, 1)
        spoken = session._say.await_args.args[0]
        self.assertIn("你想先开通哪项", spoken)
        self.assertNotIn("特斯拉", spoken)

    async def test_role_resume_uses_saved_owner_without_asking_again(self):
        session = self.make_session("role")
        session.conn.config["prompt"] = "默认角色\n[主人称呼]\n请称呼用户为「老周」。"
        resumed = voice.VoiceActivationSession(session.conn, stage="role")
        resumed._start_idle_watch = Mock()
        resumed._post = AsyncMock(return_value=["可爱女生", "霸道总裁"])
        resumed._say = AsyncMock()
        await resumed.start()
        self.assertEqual(resumed.owner_title, "老周")
        self.assertEqual(resumed.state, resumed.ASK_PERSONA)
        self.assertIn("霸道总裁", resumed._say.await_args.args[0])

    async def test_sms_cooldown_missing_seconds_uses_last_successful_send(self):
        session = self.make_session()
        session.phone = "13800138000"
        cooldown = RuntimeError("cooldown")
        cooldown.code = voice.VOICE_SMS_COOLDOWN
        session._post.side_effect = [None, cooldown]
        with patch.object(voice.time, "monotonic", return_value=100):
            await session._send_sms()
        with patch.object(voice.time, "monotonic", return_value=120):
            await session._send_sms(resending=True)
            self.assertIn("还要等40秒", session._say.await_args.args[0])
            self.assertEqual(session._sms_cooldown_remaining({"retryAfterSeconds": "12"}), 12)
            session.phone = "13900139000"
            self.assertIsNone(session._sms_cooldown_remaining(None))

    async def test_code_stage_help_answers_without_submitting_or_resending(self):
        for stage, utterance, expected in (
            ("bind", "你好，犀牛，继续吧。", "我在。收到短信后，把验证码念给我就好。"),
            ("skills", "还在吗？在吗？", "我在。收到瑞幸咖啡的短信后，把验证码念给我就好。"),
        ):
            session = self.make_session(stage)
            session.state = session.ASK_CODE if stage == "bind" else session.ASK_AUTH_CODE
            session.auth_label = "瑞幸咖啡"
            session._send_recognized_text = AsyncMock()
            model = AsyncMock(side_effect=[{"intent": "help"}, {"intent": "background"}])
            with patch.object(voice, "_ask_llm_json", model):
                await session.handle_text(utterance)
                await session.handle_text("他没有休眠，灯还亮着。")
            session._say.assert_awaited_once_with(expected)
            session._post.assert_not_awaited()
            self.assertEqual(session.state, session.ASK_CODE if stage == "bind" else session.ASK_AUTH_CODE)

    async def test_help_is_available_at_each_interactive_step(self):
        session = self.make_session()
        session._send_recognized_text = AsyncMock()
        session._help_current_step = AsyncMock()
        states = (
            session.GREET, session.CONFIRM_GREET, session.ASK_PHONE, session.CONFIRM_PHONE,
            session.RETRY_SMS, session.ASK_CODE, session.ASK_NICKNAME, session.CONFIRM_NICKNAME,
            session.ASK_PERSONA, session.CONFIRM_PERSONA, session.ASK_SUPPLEMENT,
            session.CONFIRM_SUPPLEMENT, session.RETRY_SKILLS, session.ASK_AUTH_CONSENT,
            session.ASK_AUTH_CODE, session.ASK_AUTH_OAUTH, session.RETRY_AUTH_SUMMARY,
            session.RETRY_SKILLS_COMPLETE,
        )
        session.persona_templates = ["可爱女生"]
        model = AsyncMock(return_value={"intent": "help"})
        with patch.object(voice, "_ask_llm_json", model):
            for state in states:
                session.state = state
                await session.handle_text("还在吗？现在要做什么？")
                self.assertEqual(session.state, state)
        self.assertEqual(session._help_current_step.await_count, len(states))
        session._post.assert_not_awaited()

    async def test_first_sms_cooldown_requires_explicit_resend(self):
        session = self.make_session()
        session.phone = "13800138000"
        cooldown = RuntimeError("cooldown")
        cooldown.code = voice.VOICE_SMS_COOLDOWN
        cooldown.data = {"retryAfterSeconds": 12}
        session._post.side_effect = [cooldown, None]
        await session._send_sms()
        self.assertEqual(session.state, session.RETRY_SMS)
        self.assertIn("12秒", session._say.await_args.args[0])
        model = AsyncMock(side_effect=[{"intent": "accept"}, {"intent": "resend"}])
        with patch.object(voice, "_ask_llm_json", model):
            await session._on_retry_sms("好")
            self.assertEqual(session._post.await_count, 1)
            await session._on_retry_sms("再发一条")
        self.assertEqual(session.state, session.ASK_CODE)
        self.assertEqual(session._post.await_count, 2)

    async def test_phone_ignores_unrelated_digits_and_applies_correction(self):
        session = self.make_session()
        session.state = session.ASK_PHONE
        model = AsyncMock(side_effect=[
            {"intent": "phone", "phone": "138"},
            {"intent": "unclear"},
            {"intent": "phone", "phone": "13900139000"},
        ])
        with patch.object(voice, "_ask_llm_json", model):
            await session._on_phone("138")
            await session._on_phone("周五吧")
            self.assertEqual(session.phone_digits, "138")
            await session._on_phone("13800138000，不对，是13900139000")
        model_input = model.await_args.args[2]
        self.assertEqual(model_input, "13800138000，不对，是13900139000")
        self.assertEqual(session.phone, "13900139000")
        self.assertEqual(session.state, session.CONFIRM_PHONE)

    async def test_phone_from_one_utterance_with_several_groups_is_read_back(self):
        session = self.make_session()
        session.state = session.ASK_PHONE
        text = "我的手机号是123然后456789，13"
        model = AsyncMock(return_value={"intent": "phone", "phone": "12345678913"})
        with patch.object(voice, "_ask_llm_json", model):
            await session._on_phone(text)
        self.assertEqual(model.await_args.args[2], text)
        self.assertEqual(session.phone, "12345678913")
        self.assertEqual(session.state, session.CONFIRM_PHONE)
        self.assertIn(voice.spoken_digits(session.phone), session._say.await_args.args[0])
        session._post.assert_not_awaited()

    async def test_sms_resend_cooldown_stays_in_code_state(self):
        session = self.make_session()
        session.phone = "13800138000"
        session.state = session.ASK_CODE
        cooldown = RuntimeError("provider message can change")
        cooldown.code = voice.VOICE_SMS_COOLDOWN
        cooldown.data = {"retryAfterSeconds": 12}
        session._post.side_effect = [cooldown, None]
        model = AsyncMock(return_value={"intent": "resend"})
        with patch.object(voice, "_ask_llm_json", model):
            await session._on_code("重发")
            self.assertEqual(session.state, session.ASK_CODE)
            self.assertIn("12秒", session._say.await_args.args[0])
            model.return_value = {"intent": "accept"}
            await session._on_code("好")
            self.assertEqual(session._post.await_count, 1)
            self.assertNotIn("刚才还询问", model.await_args.args[1])
            model.return_value = {"intent": "resend"}
            await session._on_code("重新发送验证码")
        self.assertEqual(session.state, session.ASK_CODE)
        self.assertEqual(session._post.await_args.args[1]["phone"], session.phone)

    async def test_wait_and_phone_input_use_one_intent_call_each(self):
        session = self.make_session()
        session.state = session.ASK_PHONE
        session.phone_digits = "138"
        session._send_recognized_text = AsyncMock()
        session._schedule_asr_ready = Mock()
        model = AsyncMock(side_effect=[
            {"intent": "wait"},
            {"intent": "phone", "phone": "00138000"},
        ])
        with patch.object(voice, "_ask_llm_json", model):
            await session.handle_text("先留在这一步，我找一下")
            self.assertEqual(model.await_count, 1)
            self.assertEqual(session._say.await_args.args[0], "好，准备好了接着说。")
            self.assertEqual(session.state, session.ASK_PHONE)
            self.assertEqual(session.phone_digits, "138")
            await session.handle_text("00138000")
        self.assertEqual(model.await_count, 2)
        self.assertEqual(session.state, session.CONFIRM_PHONE)
        self.assertEqual(session.phone, "13800138000")

    async def test_invalid_sms_uses_error_code_without_interpreting_message(self):
        session = self.make_session()
        session.state = session.ASK_CODE
        session.phone = "13800138000"
        error = RuntimeError("expired text is irrelevant")
        error.code = voice.SMS_CODE_ERROR
        session._post.side_effect = error
        with patch.object(voice, "_ask_llm_json", AsyncMock(return_value={"intent": "code", "slot": 1})):
            await session._on_code("123456")
        self.assertIn("核对验证码", session._say.await_args.args[0])
        self.assertIsNone(session._sms_retry_action)

    async def test_persona_out_of_range_keeps_candidate(self):
        session = self.make_session("role")
        session.persona_templates = ["甲", "乙", "丙"]
        session.persona_name = "乙"
        session.state = session.CONFIRM_PERSONA
        model = AsyncMock(return_value={"intent": "answer", "ordinal": 5})
        with patch.object(voice, "_ask_llm_json", model):
            await session._on_confirm_persona("不是第二个，还是第五个吧")
        self.assertEqual(model.await_args.args[2], "不是第二个，还是第五个吧")
        self.assertIn("三个角色", session._say.await_args.args[0])
        self.assertEqual(session.state, session.CONFIRM_PERSONA)
        self.assertEqual(session.persona_name, "乙")

    async def test_persona_applies_only_the_models_final_choice(self):
        session = self.make_session("role")
        session.persona_templates = ["甲", "乙", "丙"]
        session.persona_name = "乙"
        session.state = session.CONFIRM_PERSONA
        model = AsyncMock(side_effect=[
            {"intent": "unclear", "ordinal": 3},
            {"intent": "answer", "ordinal": 3},
        ])
        with patch.object(voice, "_ask_llm_json", model):
            await session._on_confirm_persona("第三个是什么来着？")
            self.assertEqual(session.persona_name, "乙")
            await session._on_confirm_persona("不选第二个了，换第三个")
        self.assertEqual(session.persona_name, "丙")
        self.assertEqual(session.state, session.CONFIRM_PERSONA)

    async def test_supplement_silence_restores_unsubmitted_draft(self):
        server = SimpleNamespace()
        session = self.make_session("role", server)
        session.state = session.ASK_SUPPLEMENT
        session.supplement_parts = ["说话温柔一点"]
        await session.give_up_and_sleep()
        session._post.assert_not_awaited()
        resumed = self.make_session("role", server)
        resumed._start_idle_watch = Mock()
        await resumed.start()
        self.assertEqual(resumed.state, resumed.ASK_SUPPLEMENT)
        self.assertEqual(resumed.supplement_parts, ["说话温柔一点"])

    async def test_supplement_end_with_content_saves_directly(self):
        session = self.make_session("role")
        session.state = session.ASK_SUPPLEMENT
        session.supplement_parts = ["说话温柔一点"]
        session._send_recognized_text = AsyncMock()
        session._save_role = AsyncMock()
        model = AsyncMock(side_effect=[{"intent": "wait"}, {"action": "end"}])
        with patch.object(voice, "_ask_llm_json", model):
            await session.handle_text("我想一下")
            self.assertEqual(session.state, session.ASK_SUPPLEMENT)
            self.assertEqual(session.supplement_parts, ["说话温柔一点"])
            await session.handle_text("没有，要补充的。")
        session._save_role.assert_awaited_once_with("说话温柔一点")
        self.assertNotEqual(session.state, session.CONFIRM_SUPPLEMENT)

    async def test_supplement_end_without_content_saves_directly(self):
        session = self.make_session("role")
        session.state = session.ASK_SUPPLEMENT
        session.supplement_parts = []
        session._send_recognized_text = AsyncMock()
        session._save_role = AsyncMock()
        model = AsyncMock(side_effect=[{"intent": "wait"}, {"action": "end"}])
        with patch.object(voice, "_ask_llm_json", model):
            await session.handle_text("我想一下")
            self.assertEqual(session.state, session.ASK_SUPPLEMENT)
            await session.handle_text("没有，要补充的。")
        session._save_role.assert_awaited_once_with("")
        self.assertNotEqual(session.state, session.CONFIRM_SUPPLEMENT)

    async def test_stalled_playback_continues_after_legacy_wait(self):
        session = self.make_session("skills")
        session.conn.client_is_speaking = True
        advance = AsyncMock()
        del session._wait_spoken
        sleep = AsyncMock()
        with patch.object(voice.asyncio, "sleep", sleep):
            await session._advance_after_skill_prompt("接下来开通瑞幸咖啡。", advance)
        self.assertEqual(sleep.await_count, 80)
        session._say.assert_awaited_once_with("接下来开通瑞幸咖啡。")
        advance.assert_awaited_once()

    async def test_role_confirmation_uses_requested_supplement_prompt(self):
        session = self.make_session("role")
        await session._ask_supplement()
        self.assertEqual(session.state, session.ASK_SUPPLEMENT)
        session._say.assert_awaited_once_with(
            "接下来可以补充角色性格，比如，说话温柔一点，不要讲大道理"
        )

    async def test_new_sms_code_replaces_the_previous_resend_offer(self):
        session = self.make_session()
        session.state = session.ASK_CODE
        session.phone = "13800138000"
        session._sms_retry_action = "resend"
        error = RuntimeError("invalid")
        error.code = voice.SMS_CODE_ERROR
        session._post.side_effect = error
        model = AsyncMock(side_effect=[{"intent": "code", "slot": 1}, {"intent": "accept"}])
        with patch.object(voice, "_ask_llm_json", model):
            await session._on_code("123456")
            self.assertIsNone(session._sms_retry_action)
            await session._on_code("好")
        self.assertEqual(session._post.await_count, 1)

    async def test_role_save_error_uses_user_facing_prompt(self):
        session = self.make_session("role")
        session.state = session.CONFIRM_SUPPLEMENT
        session._post.side_effect = RuntimeError("API 500: upstream exception")
        await session._save_role("说话温柔一点")
        self.assertEqual(session.state, session.CONFIRM_SUPPLEMENT)
        session._say.assert_awaited_once_with("刚才没能保存角色设定，要我再试一次吗？")

    async def test_skill_code_pending_acknowledges_receipt_before_polling(self):
        session = self.make_session("skills")
        session.state = session.ASK_AUTH_CODE
        session.auth_task_id = "test-task"
        session._post.return_value = {"status": "pending"}
        session._poll_auth = AsyncMock()
        with patch.object(voice, "resolve_auth_reply", AsyncMock(return_value=("code", "123456"))):
            await session._on_auth_code("123456")
        session._say.assert_awaited_once_with("验证码已经收到了，我正在确认开通结果，稍等一下。")
        session._poll_auth.assert_awaited_once_with(after_code=True)

    async def test_skill_code_submission_error_uses_user_facing_prompt(self):
        session = self.make_session("skills")
        session.state = session.ASK_AUTH_CODE
        session.auth_task_id = "test-task"
        session._post.side_effect = RuntimeError("HTTP 503: upstream unavailable")
        with patch.object(voice, "resolve_auth_reply", AsyncMock(return_value=("code", "123456"))):
            await session._on_auth_code("123456")
        self.assertEqual(session.state, session.ASK_AUTH_CODE)
        session._say.assert_awaited_once_with("刚才没能提交验证码，请再念一遍。")

    async def test_luckin_failure_gives_safe_order_history_guidance(self):
        session = self.make_session("skills")
        session.auth_service = "luckin"
        session.auth_label = "瑞幸咖啡"
        session._run_next_auth = AsyncMock()
        for error_code, expected in (
            ("PROVIDER_502", "瑞幸咖啡暂时没能开通，请确认这个账号是否在瑞幸小程序下过单。"),
            ("ORDER_HISTORY_REQUIRED", "瑞幸咖啡暂时没能开通，这个账号需要先在瑞幸小程序下过单。"),
        ):
            session._say.reset_mock()
            await session._handle_auth_result({
                "status": "failed", "errorCode": error_code, "message": "HTTP 502 from upstream",
            })
            session._say.assert_awaited_once_with(expected)

    async def test_didi_late_failure_is_discarded(self):
        session = self.make_session("skills")
        session.auth_service = "didi"
        session.auth_label = "滴滴出行"
        session._run_next_auth = AsyncMock()
        await session._handle_auth_result({
            "status": "failed", "errorCode": "PROVIDER_UNKNOWN",
        })
        session._say.assert_not_awaited()
        self.assertIsNone(session.auth_service)
        session._run_next_auth.assert_awaited_once()

    async def test_tesla_oauth_prompts_for_sms_link(self):
        session = self.make_session("skills")
        session.auth_service = "tesla"
        session.auth_label = "特斯拉"
        session._start_oauth_poll = Mock()
        session._log_tesla_auth_url = Mock()
        await session._handle_auth_result({
            "status": "waiting_oauth",
            "authUrl": "https://auth.tesla.cn/oauth2/v3/authorize",
        })
        self.assertEqual(session.state, session.ASK_AUTH_OAUTH)
        session._log_tesla_auth_url.assert_called_once_with(
            "https://auth.tesla.cn/oauth2/v3/authorize"
        )
        session._say.assert_awaited_once_with(
            "授权链接已发到您手机，请打开短信完成特斯拉登录，完成后跟我说一声。"
        )
        session._start_oauth_poll.assert_called_once()

    async def test_tesla_sms_send_failure_is_announced(self):
        session = self.make_session("skills")
        session.auth_service = "tesla"
        session.auth_label = "特斯拉"
        session._run_next_auth = AsyncMock()
        await session._handle_auth_result({"status": "failed", "errorCode": "SMS_SEND_FAILED"})
        session._say.assert_awaited_once_with("特斯拉暂时没能开通，授权链接短信没发出去。")
        session._run_next_auth.assert_awaited_once()

    async def test_authorization_success_is_announced_for_both_skills(self):
        for service, label in voice.VoiceActivationSession.AUTH_QUEUE:
            session = self.make_session("skills")
            session.auth_service = service
            session.auth_label = label
            session._run_next_auth = AsyncMock()
            await session._handle_auth_result({"status": "done"})
            session._say.assert_awaited_once_with(f"{label}已开通。")
            session._run_next_auth.assert_awaited_once()

    async def test_auth_status_error_keeps_the_existing_task(self):
        session = self.make_session("skills")
        session.auth_task_id = "existing"
        session.auth_service = "luckin"
        session.auth_label = "瑞幸咖啡"
        session._post.side_effect = [RuntimeError("network"), {"status": "waiting_code"}]
        session._run_next_auth = AsyncMock()
        await session._resume_auth()
        self.assertEqual(session.auth_task_id, "existing")
        self.assertIs(session._auth_status_after_code, False)
        session._run_next_auth.assert_not_awaited()
        with patch.object(voice, "resolve_skill_retry", AsyncMock(return_value=("retry", False))):
            await session._dispatch("再查一次")
        self.assertEqual(session.auth_task_id, "existing")
        self.assertIsNone(session._auth_status_after_code)
        self.assertEqual(session._post.await_count, 2)

    async def test_skills_completion_retries_only_the_failed_save(self):
        session = self.make_session("skills")
        session.conn.voice_onboarding = "skills"
        session._reboot_device = AsyncMock()
        session._bind_skills = AsyncMock()
        session._post.side_effect = [RuntimeError("temporary failure"), None]
        await session._finish_skills_and_reboot("瑞幸咖啡已开通。")
        session._reboot_device.assert_not_awaited()
        self.assertEqual(session.state, session.RETRY_SKILLS_COMPLETE)
        self.assertEqual(session.conn.voice_onboarding, "skills")
        with patch.object(voice, "resolve_skill_retry", AsyncMock(return_value=("retry", False))):
            await session._dispatch("再试一次")
        self.assertEqual(session._post.await_count, 2)
        session._bind_skills.assert_not_awaited()
        session._reboot_device.assert_awaited_once()
        self.assertIn("瑞幸咖啡已开通", session._say.await_args.args[0])

    async def test_failed_skill_retries_only_enabled_service(self):
        session = self.make_session("skills")
        session.auth_failed = ["瑞幸咖啡", "滴滴出行"]
        session._run_next_auth = AsyncMock()
        with patch.object(voice, "_ask_llm_json", AsyncMock(return_value={"intent": "retry", "services": ["luckin", "didi", "unknown"]})):
            await session._on_auth_summary("再试一下")
        self.assertEqual(session.auth_queue, [("luckin", "瑞幸咖啡")])
        self.assertEqual(session.auth_failed, [])


    async def test_declining_failed_skill_retry_finishes_onboarding(self):
        session = self.make_session("skills")
        session.auth_failed = ["瑞幸咖啡", "滴滴出行"]
        session._finish_auth_outcome = AsyncMock()
        with patch.object(
            voice,
            "_ask_llm_json",
            AsyncMock(return_value={"intent": "decline"}),
        ):
            await session._on_auth_summary("不试了")
        session._finish_auth_outcome.assert_awaited_once_with()

    async def test_code_uses_only_the_selected_masked_slot(self):
        model = AsyncMock(side_effect=[
            {"intent": "unclear"},
            {"intent": "code", "slot": 2},
            {"intent": "code", "slot": 3},
        ])
        with patch.object(voice, "_ask_llm_json", model):
            conn = self.make_session().conn
            self.assertEqual(await voice.resolve_sms_reply(conn, "验证码是旧的123456，别用"), ("unclear", None))
            self.assertEqual(await voice.resolve_sms_reply(conn, "别用123456，换成654321"), ("code", "654321"))
            self.assertEqual(await voice.resolve_sms_reply(conn, "654321"), ("code", None))
        for call in model.await_args_list:
            self.assertNotIn("123456", call.args[2])
            self.assertNotIn("654321", call.args[2])

    async def test_named_skill_rebinds_only_that_service(self):
        session = self.make_session("skills")
        session.include_auth = True
        session.ask_auth_consent = True
        session._named_services = ["luckin"]
        session._post.return_value = {"status": "waiting_code", "taskId": "luckin-1"}
        await session._bind_skills()
        self.assertEqual(session.auth_service, "luckin")
        self.assertIs(session._post.await_args.args[1]["rebind"], True)
        self.assertNotEqual(session.state, session.ASK_AUTH_CONSENT)

    async def test_named_tesla_does_not_start_authorization(self):
        session = self.make_session("skills")
        session.include_auth = True
        session._named_services = ["tesla"]
        session._post.return_value = {"status": "waiting_oauth"}
        await session._bind_skills()
        self.assertIsNone(session.auth_service)
        session._post.assert_not_awaited()
        session._say.assert_awaited_once_with("特斯拉暂时不能开通。")

    async def test_skip_or_existing_bind_does_not_reboot(self):
        session = self.make_session("skills")
        session._reboot_device = AsyncMock()
        session.auth_queue = []
        session.auth_skipped = ["瑞幸咖啡"]
        await session._finish_auth_outcome()
        session._reboot_device.assert_not_awaited()
        self.assertIn("现在可以开始聊天了", session._say.await_args.args[0])
        self.assertIsNone(session.conn.voice_activation_handler)

        session = self.make_session("skills")
        session._reboot_device = AsyncMock()
        session.auth_queue = [("luckin", "瑞幸咖啡")]
        session._post.return_value = {"status": "already_bound", "service": "luckin"}
        await session._run_next_auth()
        session._reboot_device.assert_not_awaited()
        self.assertEqual(session.auth_succeeded, [])

    def test_invalid_or_ambiguous_code_is_not_truncated(self):
        self.assertIsNone(voice.isolated_code("123456789"))
        self.assertIsNone(voice.extract_code("123456或者654321"))
        self.assertEqual(voice.extract_code("验证码是123456"), "123456")


class DisabledDidiOnboardingTest(unittest.IsolatedAsyncioTestCase):
    make_session = VoiceActivationFlowTest.make_session
    async def test_restore_didi_cancels_task_then_continues_luckin(self):
        session = self.make_session("skills")
        session.auth_service = "didi"
        session.auth_label = "滴滴出行"
        session.auth_task_id = "old-didi"
        session.auth_queue = [("didi", "滴滴出行"), ("luckin", "瑞幸咖啡")]
        session.auth_failed = ["滴滴出行"]
        session._post.side_effect = [{"status": "skipped"}, {"status": "waiting_code", "taskId": "luckin"}]
        await session._resume_auth()
        self.assertEqual(session.auth_service, "luckin")
        self.assertEqual(session.auth_failed, [])
        self.assertEqual([call.args[0] for call in session._post.await_args_list], [
            "/device/voice-activation/skills/auth/cancel", "/device/voice-activation/skills/auth"])
        self.assertFalse(any("滴滴" in call.args[0] for call in session._say.await_args_list))

    async def test_stale_didi_code_is_not_submitted(self):
        session = self.make_session("skills")
        session.auth_service = "didi"
        session.auth_label = "滴滴出行"
        session.auth_task_id = "old-didi"
        session._run_next_auth = AsyncMock()
        await session._on_auth_code("123456")
        self.assertEqual(session._post.await_count, 1)
        self.assertTrue(session._post.await_args.args[0].endswith("/cancel"))
        session._say.assert_not_awaited()

    async def test_old_didi_summary_is_removed_without_reprompt(self):
        session = self.make_session("skills")
        session.auth_failed = ["滴滴出行"]
        session._finish_auth_outcome = AsyncMock()
        with patch.object(voice, "_ask_llm_json", AsyncMock()) as model:
            await session._on_auth_summary("再试一下")
        model.assert_not_awaited()
        session._finish_auth_outcome.assert_awaited_once()

    async def test_named_didi_is_blocked_without_starting_general_binding(self):
        session = self.make_session("skills")
        session._named_services = ["didi"]
        await session._bind_skills()
        session._post.assert_not_awaited()
        session._say.assert_awaited_once_with("滴滴出行暂时不能开通。")

    async def test_blocked_keyword_does_not_use_model(self):
        with patch.object(voice, "_ask_llm_json", AsyncMock()) as model:
            result = await voice.resolve_skills_request(self.make_session().conn, "重新绑定滴滴")
        self.assertEqual(result, ("blocked", ["didi"]))
        model.assert_not_awaited()

    async def test_mixed_selection_only_starts_luckin(self):
        session = self.make_session("skills")
        session.auth_queue = list(session.AUTH_QUEUE)
        session._post.return_value = {"status": "waiting_code", "taskId": "luckin"}
        with patch.object(voice, "_ask_llm_json", AsyncMock(return_value={"intent": "accept", "services": ["luckin", "didi"]})):
            await session._on_auth_consent("瑞幸和滴滴都开")
        self.assertEqual(session._post.await_args.args[1]["service"], "luckin")
        self.assertFalse(any("滴滴" in call.args[0] for call in session._say.await_args_list))

    async def test_model_cannot_turn_didi_only_request_into_luckin(self):
        with patch.object(voice, "_ask_llm_json", AsyncMock(return_value={"intent": "bind", "services": ["luckin"]})):
            result = await voice.resolve_skills_request(self.make_session().conn, "帮我开通滴滴")
        self.assertEqual(result, ("blocked", ["didi"]))

    async def test_consent_cannot_turn_didi_only_request_into_luckin(self):
        session = self.make_session("skills")
        with patch.object(voice, "_ask_llm_json", AsyncMock(return_value={"intent": "accept", "services": ["luckin"]})):
            await session._on_auth_consent("只开通滴滴")
        session._post.assert_not_awaited()
        session._say.assert_awaited_once_with("滴滴出行暂时不能开通。")

    async def test_old_didi_repeat_cannot_ask_for_code(self):
        session = self.make_session("skills")
        session.auth_service = "didi"
        session.auth_label = "滴滴出行"
        session.state = session.ASK_AUTH_CODE
        session._run_next_auth = AsyncMock()
        await session._repeat_prompt()
        session._say.assert_not_awaited()
        session._run_next_auth.assert_awaited_once()

    async def test_restored_didi_failure_summary_finishes_without_empty_prompt(self):
        session = self.make_session("skills")
        session.auth_failed = ["滴滴出行"]
        session.state = session.RETRY_AUTH_SUMMARY
        session._finish_auth_outcome = AsyncMock()
        await session._repeat_prompt()
        session._say.assert_not_awaited()
        session._finish_auth_outcome.assert_awaited_once()


    async def test_didi_mention_does_not_override_decline_all(self):
        session = self.make_session("skills")
        session.auth_queue = list(session.AUTH_QUEUE)
        session._finish_skills_without_reboot = AsyncMock()
        with patch.object(voice, "_ask_llm_json", AsyncMock(side_effect=[{"intent": "decline"}, {"refuse": True}])):
            await session._on_auth_consent("滴滴不用了，全部都先不开")
        session._finish_skills_without_reboot.assert_awaited_once()
        session._say.assert_not_awaited()

    async def test_unbind_confirmation_takes_priority_over_stale_didi(self):
        session = self.make_session("skills")
        session.auth_service = "didi"
        session.auth_label = "滴滴出行"
        session.auth_task_id = "old-didi"
        session.state = session.CONFIRM_UNBIND
        session._state_before_unbind = session.ASK_AUTH_CODE
        session._unbind_code = "1234"
        session._run_next_auth = AsyncMock()
        await session._repeat_prompt()
        self.assertEqual(session.state, session.CONFIRM_UNBIND)
        self.assertIn("1234", session._unbind_code)
        session._run_next_auth.assert_not_awaited()
        session._post.assert_not_awaited()
        await session._cancel_unbind()
        self.assertEqual(session.state, session.ASK_AUTH_CODE)
        await session._repeat_prompt()
        session._run_next_auth.assert_awaited_once()
        self.assertTrue(session._post.await_args.args[0].endswith("/cancel"))

    async def test_saved_didi_draft_is_skipped_on_session_start(self):
        server = SimpleNamespace(_voice_onboarding_drafts={})
        session = self.make_session("skills", server=server)
        server._voice_onboarding_drafts[("test-device", "skills")] = (voice.time.monotonic(), {
            "state": session.ASK_AUTH_CODE, "auth_service": "didi", "auth_label": "滴滴出行",
            "auth_task_id": "old-didi", "auth_queue": [("luckin", "瑞幸咖啡")],
        })
        session._start_idle_watch = Mock()
        session._post.side_effect = [{"status": "skipped"}, {"status": "waiting_code", "taskId": "luckin"}]
        await session.start()
        self.assertEqual(session.auth_service, "luckin")
        self.assertEqual(session.state, session.ASK_AUTH_CODE)
        self.assertFalse(any("滴滴" in call.args[0] for call in session._say.await_args_list))

    async def test_old_didi_poll_does_not_query_status(self):
        session = self.make_session("skills")
        session.auth_service = "didi"
        session.auth_label = "滴滴出行"
        session.auth_task_id = "old-didi"
        session._run_next_auth = AsyncMock()
        await session._poll_auth(after_code=True)
        self.assertEqual(session._post.await_count, 1)
        self.assertTrue(session._post.await_args.args[0].endswith("/cancel"))


if __name__ == "__main__":
    unittest.main()
