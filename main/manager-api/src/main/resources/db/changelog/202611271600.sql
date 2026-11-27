-- 为 ai_agent 增加 owner_title（主人称呼）字段，并从既有 system_prompt 回填历史数据（幂等）
SET @col_exists = (
    SELECT COUNT(*)
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'ai_agent'
      AND COLUMN_NAME = 'owner_title'
);
SET @sql = IF(
    @col_exists = 0,
    'ALTER TABLE `ai_agent` ADD COLUMN `owner_title` varchar(64) DEFAULT NULL COMMENT ''主人称呼'' AFTER `agent_name`',
    'SELECT 1'
);
PREPARE stmt FROM @sql;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

-- 从历史语音引导写入的 system_prompt 段落（[主人称呼]\n请称呼用户为「xxx」。）回填 owner_title
UPDATE `ai_agent`
SET `owner_title` = TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(`system_prompt`, '请称呼用户为「', -1), '」', 1))
WHERE (`owner_title` IS NULL OR TRIM(`owner_title`) = '')
  AND `system_prompt` LIKE '%[主人称呼]%请称呼用户为「%」%'
  AND CHAR_LENGTH(TRIM(SUBSTRING_INDEX(SUBSTRING_INDEX(`system_prompt`, '请称呼用户为「', -1), '」', 1))) BETWEEN 1 AND 32;
