-- 端到端语音模型：密钥和男女声映射在模型配置页编辑。
-- 当前连哪一家仍由智能体角色配置的「端到端语音」决定。

DELETE FROM `ai_model_provider` WHERE `id` IN ('SYSTEM_E2E_Tencent', 'SYSTEM_E2E_Doubao', 'SYSTEM_E2E_Qwen');
INSERT INTO `ai_model_provider` (`id`, `model_type`, `provider_code`, `name`, `fields`, `sort`, `creator`, `create_date`, `updater`, `update_date`) VALUES
('SYSTEM_E2E_Tencent', 'e2e', 'tencent', '腾讯端到端语音',
'[{"key":"appid","label":"AppId","type":"string"},{"key":"secret_id","label":"SecretId","type":"password"},{"key":"secret_key","label":"SecretKey","type":"password"},{"key":"host","label":"接入域名","type":"string"},{"key":"female_model","label":"女声模型","type":"string"},{"key":"male_model","label":"男声模型","type":"string"},{"key":"timeout_sec","label":"超时(秒)","type":"number"},{"key":"vad_silence_ms","label":"静音提交(毫秒)","type":"number"}]',
1, 1, NOW(), 1, NOW());
INSERT INTO `ai_model_provider` (`id`, `model_type`, `provider_code`, `name`, `fields`, `sort`, `creator`, `create_date`, `updater`, `update_date`) VALUES
('SYSTEM_E2E_Doubao', 'e2e', 'doubao', '豆包端到端语音',
'[{"key":"api_key","label":"API密钥","type":"password"},{"key":"url","label":"服务地址","type":"string"},{"key":"model","label":"模型","type":"string"},{"key":"female_voice","label":"女声音色","type":"string"},{"key":"male_voice","label":"男声音色","type":"string"},{"key":"vad_silence_ms","label":"静音提交(毫秒)","type":"number"}]',
2, 1, NOW(), 1, NOW());
INSERT INTO `ai_model_provider` (`id`, `model_type`, `provider_code`, `name`, `fields`, `sort`, `creator`, `create_date`, `updater`, `update_date`) VALUES
('SYSTEM_E2E_Qwen', 'e2e', 'qwen', '千问端到端语音',
'[{"key":"api_key","label":"API密钥","type":"password"},{"key":"url","label":"服务地址","type":"string"},{"key":"model","label":"模型","type":"string"},{"key":"female_voice","label":"女声音色","type":"string"},{"key":"male_voice","label":"男声音色","type":"string"},{"key":"vad_silence_ms","label":"静音提交(毫秒)","type":"number"}]',
3, 1, NOW(), 1, NOW());

DELETE FROM `ai_model_config` WHERE `id` IN ('E2E_Tencent', 'E2E_Doubao', 'E2E_Qwen');
INSERT INTO `ai_model_config` VALUES ('E2E_Tencent', 'e2e', 'tencent', '腾讯端到端语音', 0, 1,
'{"type": "tencent", "appid": "", "secret_id": "", "secret_key": "", "host": "mps.cloud.tencent.com", "female_model": "audio-s-realtime-3.0", "male_model": "audio-gg-3.8-live", "timeout_sec": "60", "vad_silence_ms": "600"}',
NULL, NULL, 1, NULL, NULL, NULL, NULL);
INSERT INTO `ai_model_config` VALUES ('E2E_Doubao', 'e2e', 'doubao', '豆包端到端语音', 0, 1,
'{"type": "doubao", "api_key": "", "url": "wss://openspeech.bytedance.com/api/v3/realtime", "model": "1.3.0.0", "female_voice": "zh_female_vv_jupiter_bigtts", "male_voice": "zh_male_yunzhou_jupiter_bigtts", "vad_silence_ms": "600"}',
NULL, NULL, 2, NULL, NULL, NULL, NULL);
INSERT INTO `ai_model_config` VALUES ('E2E_Qwen', 'e2e', 'qwen', '千问端到端语音', 0, 1,
'{"type": "qwen", "api_key": "", "url": "wss://cn-beijing.maas.qianwenaiapi.com/api-ws/v1/realtime", "model": "qwen3.8-omni-flash-realtime", "female_voice": "Tina", "male_voice": "Ethan", "vad_silence_ms": "600"}',
NULL, NULL, 3, NULL, NULL, NULL, NULL);

UPDATE `ai_model_config` SET
`remark` = '腾讯 MPS 端到端。女声用 audio-s-realtime-3.0，男声用 audio-gg-3.8-live，不要填音色或语速。密钥留空时仍使用 config.yaml 里的同名配置。当前连哪一家在智能体角色配置里选。'
WHERE `id` = 'E2E_Tencent';
UPDATE `ai_model_config` SET
`remark` = '豆包端到端实时语音（WebSocket）。女声 zh_female_vv_jupiter_bigtts，男声 zh_male_yunzhou_jupiter_bigtts。密钥留空时仍使用 config.yaml。当前连哪一家在智能体角色配置里选。'
WHERE `id` = 'E2E_Doubao';
UPDATE `ai_model_config` SET
`remark` = '千问 qwen3.8-omni-flash-realtime。女声 Tina，男声 Ethan。密钥留空时仍使用 config.yaml。当前连哪一家在智能体角色配置里选。'
WHERE `id` = 'E2E_Qwen';
