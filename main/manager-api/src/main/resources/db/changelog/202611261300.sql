-- 账号绑定手机号与 OTA 升级短信通知开关（默认关闭）。

SET @add_mobile = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `sys_user` ADD COLUMN `mobile` varchar(32) NULL COMMENT ''绑定手机号'' AFTER `username`',
        'SELECT 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'sys_user'
      AND COLUMN_NAME = 'mobile'
);
PREPARE stmt FROM @add_mobile;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @add_mobile_uk = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `sys_user` ADD UNIQUE KEY `uk_sys_user_mobile` (`mobile`)',
        'SELECT 1'
    )
    FROM information_schema.STATISTICS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'sys_user'
      AND INDEX_NAME = 'uk_sys_user_mobile'
);
PREPARE stmt FROM @add_mobile_uk;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @add_sms_ota = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `sys_user` ADD COLUMN `sms_ota_enabled` tinyint unsigned NOT NULL DEFAULT 0 COMMENT ''是否开启OTA升级短信通知(0关闭/1开启)'' AFTER `mobile`',
        'SELECT 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'sys_user'
      AND COLUMN_NAME = 'sms_ota_enabled'
);
PREPARE stmt FROM @add_sms_ota;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
