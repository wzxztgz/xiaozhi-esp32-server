-- RAGFlow 嵌入模型标识必须带厂商：text-embedding-v4 -> text-embedding-v4@Tongyi-Qianwen

UPDATE `ai_model_config`
SET `config_json` = JSON_SET(
        CAST(`config_json` AS JSON),
        '$.embedding_model',
        CONCAT(
            JSON_UNQUOTE(JSON_EXTRACT(CAST(`config_json` AS JSON), '$.embedding_model')),
            '@Tongyi-Qianwen'
        )
    )
WHERE `model_code` = 'ragflow'
  AND JSON_UNQUOTE(JSON_EXTRACT(CAST(`config_json` AS JSON), '$.embedding_model')) IN (
      'text-embedding-v4',
      'text-embedding-v3',
      'text-embedding-v2'
  );

UPDATE `ai_rag_dataset`
SET `embedding_model` = CONCAT(`embedding_model`, '@Tongyi-Qianwen')
WHERE `embedding_model` IN ('text-embedding-v4', 'text-embedding-v3', 'text-embedding-v2');

UPDATE `ai_rag_dataset`
SET `embedding_model` = CONCAT(`embedding_model`, '@OpenAI')
WHERE `embedding_model` IN (
    'text-embedding-3-small',
    'text-embedding-3-large',
    'text-embedding-ada-002'
);

UPDATE `ai_rag_dataset`
SET `embedding_model` = CONCAT(`embedding_model`, '@BAAI')
WHERE `embedding_model` LIKE 'BAAI/%'
  AND `embedding_model` NOT LIKE '%@%';
