INSERT INTO sys_params (id, param_code, param_value, value_type, param_type, remark)
SELECT 678, 'agent.common_prompt', '', 'string', 0, '角色通用提示词'
WHERE NOT EXISTS (SELECT 1 FROM sys_params WHERE param_code = 'agent.common_prompt');
