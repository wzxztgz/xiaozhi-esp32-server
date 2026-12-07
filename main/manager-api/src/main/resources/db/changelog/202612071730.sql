-- 知识库一键发布：发布后全部用户的智能体自动使用，无需逐个挂载。

SET @add_rag_dataset_published = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `ai_rag_dataset` ADD COLUMN `published` tinyint NOT NULL DEFAULT 0 COMMENT ''是否发布给全部用户(0否 1是)'' AFTER `status`',
        'SELECT 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'ai_rag_dataset'
      AND COLUMN_NAME = 'published'
);
PREPARE stmt FROM @add_rag_dataset_published;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
