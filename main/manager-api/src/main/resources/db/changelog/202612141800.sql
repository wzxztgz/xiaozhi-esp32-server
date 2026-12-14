ALTER TABLE `ai_rag_dataset`
    ADD COLUMN `excluded_user_ids` varchar(2000) DEFAULT NULL COMMENT '发布时排除的账号 ID';

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 683, 'agent.common_prompt.excluded_user_ids', '', 'string', 0, '通用提示词排除的账号 ID'
WHERE NOT EXISTS (SELECT 1 FROM `sys_params` WHERE param_code = 'agent.common_prompt.excluded_user_ids');
