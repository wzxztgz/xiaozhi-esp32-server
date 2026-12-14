-- 语聊服务配置。账号与好友关系沿用留言业务服务。
INSERT INTO sys_params (id, param_code, param_value, value_type, param_type, remark)
SELECT 679, 'voice_call.enabled', 'false', 'boolean', 1, '语聊呼叫功能开关，默认关闭'
WHERE NOT EXISTS (SELECT 1 FROM sys_params WHERE param_code = 'voice_call.enabled');

INSERT INTO sys_params (id, param_code, param_value, value_type, param_type, remark)
SELECT 680, 'voice_call.base_url', '', 'string', 1, '语聊服务 HTTPS 根地址，例如 https://call.example.com'
WHERE NOT EXISTS (SELECT 1 FROM sys_params WHERE param_code = 'voice_call.base_url');

INSERT INTO sys_params (id, param_code, param_value, value_type, param_type, remark)
SELECT 681, 'voice_call.token', '', 'string', 1, '语聊服务后台 Bearer 凭据，仅 manager-api 使用'
WHERE NOT EXISTS (SELECT 1 FROM sys_params WHERE param_code = 'voice_call.token');

INSERT INTO sys_params (id, param_code, param_value, value_type, param_type, remark)
SELECT 682, 'voice_call.timeout_ms', '5000', 'number', 1, '语聊服务 HTTP 请求超时时间（毫秒），默认 5000'
WHERE NOT EXISTS (SELECT 1 FROM sys_params WHERE param_code = 'voice_call.timeout_ms');
