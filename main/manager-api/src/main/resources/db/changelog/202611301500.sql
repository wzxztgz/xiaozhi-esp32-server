-- -------------------------------------------------------
-- 语音激活绑定二次确认开关（2026-11-30）
-- 默认开启回读确认；设为 false 可临时跳过称呼/手机号/昵称/性格的二次确认。
-- -------------------------------------------------------

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 668, 'server.voice_activation.confirm_enabled', 'true', 'boolean', 1,
 '语音激活绑定二次确认开关，默认开启。设为 false 可临时跳过称呼、手机号、昵称、性格的回读确认'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params`
    WHERE param_code = 'server.voice_activation.confirm_enabled' OR id = 668
);
