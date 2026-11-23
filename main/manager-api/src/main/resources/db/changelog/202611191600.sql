-- 用户角色：0 普通用户，1 超级管理员，2 普通管理员。
-- super_admin 仍只在超级管理员时为 1，现有超管接口不用改语义。

ALTER TABLE `sys_user`
    ADD COLUMN `role_type` TINYINT NOT NULL DEFAULT 0 COMMENT '角色 0普通用户 1超级管理员 2普通管理员' AFTER `super_admin`;

UPDATE `sys_user` SET `role_type` = 1 WHERE `super_admin` = 1;

-- 留空时使用 application.yml 的 xiaozhi.server-log.dir（或环境变量 XIAOZHI_SERVER_LOG_DIR）。
INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 666, 'server.log_dir', '', 'string', 1, 'xiaozhi-server 日志目录绝对路径，即 tmp 目录。留空时使用配置 xiaozhi.server-log.dir'
WHERE NOT EXISTS (SELECT 1 FROM `sys_params` WHERE param_code = 'server.log_dir' OR id = 666);
