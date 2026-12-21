-- 用户可同时拥有多个附加角色（2 普通管理员、3 OTA管理员），权限取并集。
-- 超级管理员仍由 sys_user.super_admin / role_type=1 标识且全系统唯一，不写入本表。

CREATE TABLE IF NOT EXISTS `sys_user_role` (
  `id` varchar(32) NOT NULL COMMENT '主键ID',
  `user_id` bigint NOT NULL COMMENT '用户ID',
  `role_type` tinyint NOT NULL COMMENT '角色 2普通管理员 3OTA管理员',
  `create_date` datetime DEFAULT NULL COMMENT '创建时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_sys_user_role` (`user_id`, `role_type`),
  KEY `idx_sys_user_role_type` (`role_type`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='用户附加角色表';

INSERT INTO `sys_user_role` (`id`, `user_id`, `role_type`, `create_date`)
SELECT REPLACE(UUID(), '-', ''), u.`id`, u.`role_type`, NOW()
FROM `sys_user` u
WHERE u.`role_type` IN (2, 3)
  AND u.`super_admin` <> 1
  AND NOT EXISTS (
      SELECT 1 FROM `sys_user_role` r WHERE r.`user_id` = u.`id` AND r.`role_type` = u.`role_type`
  );

UPDATE `sys_user` SET `role_type` = 0 WHERE `role_type` IN (2, 3);

ALTER TABLE `sys_user`
    MODIFY COLUMN `role_type` TINYINT NOT NULL DEFAULT 0 COMMENT '1超级管理员 0其他（附加角色见 sys_user_role）';
