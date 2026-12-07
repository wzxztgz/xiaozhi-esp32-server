-- 豆包语音合成2.0（流式，TTS_HSDSTTS_V2）增加德语音色。
-- Stella：教学 / 客服女声；Sven：通用 / 教学男声。
-- 官方试听地址未公开到现有 CDN 路径，voice_demo 留空，管理台不展示试听。

INSERT INTO `ai_tts_voice`
(`id`, `tts_model_id`, `name`, `tts_voice`, `languages`, `voice_demo`, `remark`,
 `reference_audio`, `reference_text`, `sort`, `creator`, `create_date`, `updater`, `update_date`)
SELECT 'TTS_HSDSTTS_V2_0042', 'TTS_HSDSTTS_V2', 'Stella', 'de_female_bv081_uranus_bigtts',
 '德语', NULL, NULL, NULL, NULL, 42, NULL, NOW(), NULL, NOW()
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM `ai_tts_voice`
    WHERE `id` = 'TTS_HSDSTTS_V2_0042'
       OR (`tts_model_id` = 'TTS_HSDSTTS_V2' AND `tts_voice` = 'de_female_bv081_uranus_bigtts')
);

INSERT INTO `ai_tts_voice`
(`id`, `tts_model_id`, `name`, `tts_voice`, `languages`, `voice_demo`, `remark`,
 `reference_audio`, `reference_text`, `sort`, `creator`, `create_date`, `updater`, `update_date`)
SELECT 'TTS_HSDSTTS_V2_0043', 'TTS_HSDSTTS_V2', 'Sven', 'de_male_sven_uranus_bigtts',
 '德语', NULL, NULL, NULL, NULL, 43, NULL, NOW(), NULL, NOW()
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM `ai_tts_voice`
    WHERE `id` = 'TTS_HSDSTTS_V2_0043'
       OR (`tts_model_id` = 'TTS_HSDSTTS_V2' AND `tts_voice` = 'de_male_sven_uranus_bigtts')
);
