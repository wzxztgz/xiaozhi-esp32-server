-- 知识库召回参数。重排序模型使用 RAGFlow 上已配置的模型，这里只保存检索参数。空值表示沿用 RAGFlow 默认。

SET @add_rag_similarity_threshold = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `ai_rag_dataset` ADD COLUMN `similarity_threshold` decimal(4,3) DEFAULT NULL COMMENT ''相似度阈值，空则使用 RAGFlow 默认''',
        'SELECT 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'ai_rag_dataset'
      AND COLUMN_NAME = 'similarity_threshold'
);
PREPARE stmt FROM @add_rag_similarity_threshold;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @add_rag_vector_similarity_weight = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `ai_rag_dataset` ADD COLUMN `vector_similarity_weight` decimal(4,3) DEFAULT NULL COMMENT ''向量相似度权重，空则使用 RAGFlow 默认''',
        'SELECT 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'ai_rag_dataset'
      AND COLUMN_NAME = 'vector_similarity_weight'
);
PREPARE stmt FROM @add_rag_vector_similarity_weight;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @add_rag_top_k = (
    SELECT IF(
        COUNT(*) = 0,
        'ALTER TABLE `ai_rag_dataset` ADD COLUMN `top_k` int DEFAULT NULL COMMENT ''参与重排的 Top K，空则使用 RAGFlow 默认''',
        'SELECT 1'
    )
    FROM information_schema.COLUMNS
    WHERE TABLE_SCHEMA = DATABASE()
      AND TABLE_NAME = 'ai_rag_dataset'
      AND COLUMN_NAME = 'top_k'
);
PREPARE stmt FROM @add_rag_top_k;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
