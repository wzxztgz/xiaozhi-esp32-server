-- 联网搜索默认改为先回答、确有实时信息再搜。
-- 只改仍是旧默认描述的系统参数和插件字段，手改过的不动。

UPDATE `sys_params`
SET `param_value` = '仅当问题依赖你不知道的实时信息时才调用，例如最新新闻、刚发生的事、具体网页内容。闲聊、常识、计算、翻译和已经知道的事实直接回答，不要调用。',
    `remark` = '联网搜索工具描述。默认先用模型回答，只有不知道的实时信息才调用。留空时使用这句'
WHERE `param_code` = 'plugins.web_search.description'
  AND `param_value` = '联网搜索工具。当用户明确需要联网搜索问题时使用此工具。';

UPDATE `ai_model_provider`
SET `fields` = REPLACE(
    `fields`,
    '联网搜索工具。当用户明确需要联网搜索问题时使用此工具。',
    '仅当问题依赖你不知道的实时信息时才调用，例如最新新闻、刚发生的事、具体网页内容。闲聊、常识、计算、翻译和已经知道的事实直接回答，不要调用。'
)
WHERE `id` = 'SYSTEM_PLUGIN_WEB_SEARCH'
  AND `fields` LIKE '%联网搜索工具。当用户明确需要联网搜索问题时使用此工具。%';
