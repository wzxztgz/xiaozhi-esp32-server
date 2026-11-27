-- -------------------------------------------------------
-- 补齐「霸道总裁」音色试听链接（voice_demo）
-- 前端 roleConfig.vue 仅在 voice_demo 非空时显示试听播放按钮。
-- -------------------------------------------------------

UPDATE `ai_tts_voice`
SET `voice_demo` = 'https://lf3-static.bytednsdoc.com/obj/eden-cn/lm_hz_ihsph/ljhwZthlaukjlkulzlp/portal/bigtts/ICL_zh_male_badaoshaoye_tob.wav',
    `update_date` = NOW()
WHERE `id` = 'TTS_HSDSTTS_V2_0041'
   OR (`tts_model_id` = 'TTS_HSDSTTS_V2' AND `tts_voice` = 'ICL_uranus_male_zh_badaoshaoye_tob_v3');
