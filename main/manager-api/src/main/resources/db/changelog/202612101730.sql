-- RAGFlow 嵌入模型：模型配置里可改默认值，未填写时新建知识库使用 text-embedding-v4。

ALTER TABLE `ai_rag_dataset`
    MODIFY COLUMN `embedding_model` varchar(128) DEFAULT NULL COMMENT '嵌入模型名称';

UPDATE `ai_model_provider`
SET `fields` = JSON_ARRAY_APPEND(
        CAST(`fields` AS JSON),
        '$',
        CAST('{"key":"embedding_model","type":"string","label":"嵌入模型"}' AS JSON)
    )
WHERE `id` = 'SYSTEM_RAG_ragflow'
  AND JSON_SEARCH(CAST(`fields` AS JSON), 'one', 'embedding_model', NULL, '$[*].key') IS NULL;

UPDATE `ai_model_config`
SET `config_json` = JSON_SET(CAST(`config_json` AS JSON), '$.embedding_model', 'text-embedding-v4')
WHERE `model_code` = 'ragflow'
  AND (
      JSON_EXTRACT(CAST(`config_json` AS JSON), '$.embedding_model') IS NULL
      OR JSON_UNQUOTE(JSON_EXTRACT(CAST(`config_json` AS JSON), '$.embedding_model')) = ''
  );

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 677, 'knowledge.embedding.backfill.v1', '0', 'string', 1,
 '启动后把所有账户已有知识库的嵌入模型对齐到 RAG 配置。1 表示已完成。'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params` WHERE param_code = 'knowledge.embedding.backfill.v1' OR id = 677
);
