-- -------------------------------------------------------
-- 服务端日志时间戳显示到毫秒（2026-11-19）
-- 只改仍为秒精度的默认格式，已含 .SSS 的自定义格式不动。
-- -------------------------------------------------------

UPDATE `sys_params`
SET `param_value` = REPLACE(`param_value`, '{time:YYYY-MM-DD HH:mm:ss}', '{time:YYYY-MM-DD HH:mm:ss.SSS}')
WHERE `param_code` = 'log.log_format_file'
  AND `param_value` LIKE '%{time:YYYY-MM-DD HH:mm:ss}%'
  AND `param_value` NOT LIKE '%{time:YYYY-MM-DD HH:mm:ss.SSS}%';

UPDATE `sys_params`
SET `param_value` = REPLACE(`param_value`, '{time:YYMMDD HH:mm:ss}', '{time:YYMMDD HH:mm:ss.SSS}')
WHERE `param_code` = 'log.log_format'
  AND `param_value` LIKE '%{time:YYMMDD HH:mm:ss}%'
  AND `param_value` NOT LIKE '%{time:YYMMDD HH:mm:ss.SSS}%';
