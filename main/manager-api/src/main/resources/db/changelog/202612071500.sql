INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 676, 'log.enable_performance_trace', 'false', 'boolean', 1,
 '服务端语音性能日志。保存后在服务端管理中更新配置，应用到正在运行的服务端。'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params` WHERE param_code = 'log.enable_performance_trace' OR id = 676
);
