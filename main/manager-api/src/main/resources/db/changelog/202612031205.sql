-- 豆包端到端实时语音升级至 3.0（Seeduplex 全双工）协议与固定模型 1.2.6.1。
UPDATE `ai_model_config`
SET `config_json` = JSON_SET(
        `config_json`,
        '$.url', 'wss://openspeech.bytedance.com/api/v3/duplex/realtime/dialogue',
        '$.model', '1.2.6.1'
    ),
    `remark` = '豆包端到端实时语音 3.0（Seeduplex 全双工 WebSocket）。固定模型 1.2.6.1，女声 zh_female_vv_jupiter_bigtts，男声 zh_male_yunzhou_jupiter_bigtts。密钥留空时仍使用 config.yaml。当前连哪一家在智能体角色配置里选。'
WHERE `id` = 'E2E_Doubao';
