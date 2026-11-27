-- 账号类型（普通账号 / 语音绑定动态账号）与登录开关（独立于 status 总开关）。

SET @add_account_type = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `sys_user` ADD COLUMN `account_type` tinyint unsigned NOT NULL DEFAULT 0 COMMENT ''账号类型(0普通账号/1语音绑定账号)'' AFTER `role_type`',
        'SELECT 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'sys_user'
      AND COLUMN_NAME = 'account_type'
);
PREPARE stmt FROM @add_account_type;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @add_allow_login = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `sys_user` ADD COLUMN `allow_login` tinyint unsigned NOT NULL DEFAULT 1 COMMENT ''是否允许登录(0禁止/1允许)'' AFTER `account_type`',
        'SELECT 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'sys_user'
      AND COLUMN_NAME = 'allow_login'
);
PREPARE stmt FROM @add_allow_login;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
