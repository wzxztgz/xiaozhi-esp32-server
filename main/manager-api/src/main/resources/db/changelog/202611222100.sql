-- 端到端断句静音默认改为 300 毫秒。只改仍是旧默认 600 的配置，手改过的不动。

UPDATE `ai_model_config`
SET `config_json` = JSON_SET(`config_json`, '$.vad_silence_ms', '300')
WHERE `id` IN ('E2E_Tencent', 'E2E_Doubao', 'E2E_Qwen')
  AND JSON_UNQUOTE(JSON_EXTRACT(`config_json`, '$.vad_silence_ms')) = '600';
