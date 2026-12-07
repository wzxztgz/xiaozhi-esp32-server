-- -------------------------------------------------------
-- 好友关系与语音留言业务服务对接系统参数（2026-12-02）
-- 配置入口：智控台 -> 参数管理，param_type=1 在页面可配置。
-- 当 voice_message.enabled 为 true 且 voice_message.base_url 非空时，
-- 开启意图识别的智能体会下发 send_voice_message 函数调用插件。
-- voice_message.token 仅由 manager-api 调用留言业务服务时使用，不下发给设备端。
-- -------------------------------------------------------

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 669, 'voice_message.enabled', 'true', 'boolean', 1,
 '好友与语音留言功能总开关，默认开启。需同时配置 voice_message.base_url 后生效'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params`
    WHERE param_code = 'voice_message.enabled' OR id = 669
);

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 670, 'voice_message.base_url', '', 'string', 1,
 '留言业务服务根地址，例如 https://voice.example.com'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params`
    WHERE param_code = 'voice_message.base_url' OR id = 670
);

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 671, 'voice_message.token', '', 'string', 1,
 '留言业务服务后台凭据（Authorization: Bearer token），仅后台使用，严禁转交设备'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params`
    WHERE param_code = 'voice_message.token' OR id = 671
);

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 672, 'voice_message.timeout_ms', '5000', 'number', 1,
 '调用留言业务服务单次 HTTP 请求超时时间（毫秒），默认 5000'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params`
    WHERE param_code = 'voice_message.timeout_ms' OR id = 672
);
