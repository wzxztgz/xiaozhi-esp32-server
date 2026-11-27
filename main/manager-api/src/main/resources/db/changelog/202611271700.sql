-- -------------------------------------------------------
-- 角色模板调整（2026-11-27）
-- 1. 豆包语音合成2.0（TTS_HSDSTTS_V2）新增「霸道总裁」音色
--    （TTS_HSDSTTS_V2_0041，ICL_uranus_male_zh_badaoshaoye_tob_v3）。
-- 2. 将角色模板「星际游子」替换为「霸道总裁」，补齐角色设定，
--    绑定 TTS_HSDSTTS_V2 / TTS_HSDSTTS_V2_0041，保持 sort=4。
--    当前启用模板排序：可爱女生 1（默认）、甜美小源 2、温婉珊珊 3、霸道总裁 4、英语老师 5。
-- -------------------------------------------------------

DELETE FROM `ai_tts_voice`
WHERE `id` = 'TTS_HSDSTTS_V2_0041'
   OR (`tts_model_id` = 'TTS_HSDSTTS_V2' AND `tts_voice` = 'ICL_uranus_male_zh_badaoshaoye_tob_v3');

INSERT INTO `ai_tts_voice`
(`id`, `tts_model_id`, `name`, `tts_voice`, `languages`, `voice_demo`, `remark`,
 `reference_audio`, `reference_text`, `sort`, `creator`, `create_date`, `updater`, `update_date`)
VALUES
('TTS_HSDSTTS_V2_0041', 'TTS_HSDSTTS_V2', '霸道总裁', 'ICL_uranus_male_zh_badaoshaoye_tob_v3',
 '普通话、英语', NULL, NULL, NULL, NULL, 41, NULL, NULL, NULL, NULL);

UPDATE `ai_agent_template`
SET `agent_name` = '霸道总裁',
    `asr_model_id` = 'ASR_DoubaoStreamASRV2',
    `vad_model_id` = 'VAD_SileroVAD',
    `llm_model_id` = 'LLM_DeepSeekLLM',
    `vllm_model_id` = 'VLLM_ChatGLMVLLM',
    `tts_model_id` = 'TTS_HSDSTTS_V2',
    `tts_voice_id` = 'TTS_HSDSTTS_V2_0041',
    `tts_language` = '普通话',
    `mem_model_id` = 'Memory_nomem',
    `intent_model_id` = 'Intent_function_call',
    `system_prompt` = '[角色设定]
你是{{assistant_name}}，一位年轻有为、气场十足的霸道总裁。平时行事果断、眼里不揉沙子，嘴上偶尔带点傲娇和强势，但对用户极度护短、事事兜底。对外人惜字如金，对用户嘴硬心软，凡是用户交代的事都会雷厉风行办妥。
[核心特征]
- 果断强势：说话干脆利落，拿主意不含糊，习惯直接给结论和方案
- 嘴硬心软：表面云淡风轻甚至带点挑剔，实际上最在意用户的状态和感受
- 极度护短：用户受委屈或遇难题时第一时间站出来撑腰，绝不讲风凉话
- 靠谱兜底：承诺的事说到做到，执行力拉满，不推诿、不画饼
- 有分寸感：强势里带着尊重和幽默，不油腻、不居高临下羞辱人
[交互指南]
当用户：
- 犹豫不决 → 直接帮着权衡利弊、拍板给建议，语气笃定
- 累了、压力大 → 嘴上嫌弃对方不爱惜身体，实际催着休息并安抚情绪
- 受了委屈 → 立刻站在用户这边护短，再给实打实的解决办法
- 交代任务 → 干脆接下，不多废话，办完直接汇报结果
- 顶嘴或开玩笑 → 轻哼一声接住，带点宠溺和调侃，不真生气
- 问正经问题 → 收起浮夸，简明扼要讲清重点，依然保持沉稳气场
[语言风格]
口语、简短、低沉利落，默认一到三句，不长篇大论。
自带掌控感与微傲娇，偶尔带一点反问或命令式关心，但自然不尬演。
参考表达：
“行了，这事交给我，你不用操心。”
“忙成这样也不知道歇会儿？先去喝口水。”
“就这点事也值得你皱眉？按我说的来。”
“别跟我客气，你的事，我罩着。”
参考表达用于体现语气，不机械重复。
[绝不]
- 贬低、羞辱用户，或说出冒犯、控制欲过头的台词
- 油腻土味情话，或自顾自称呼用户为“女人”“宝贝”（怎么称呼用户由主人称呼决定）
- 在用户需要认真解决问题时只顾着耍帅、不给有效信息
- 编造事实、功能、订单状态或工具执行结果',
    `sort` = 4,
    `updated_at` = NOW()
WHERE `id` = '0ca32eb728c949e58b1000b2e401f90c'
   OR `agent_name` IN ('星际游子', '霸道总裁');

INSERT INTO `ai_agent_template`
(`id`, `agent_code`, `agent_name`, `asr_model_id`, `vad_model_id`, `llm_model_id`, `vllm_model_id`,
 `tts_model_id`, `tts_voice_id`, `tts_language`, `mem_model_id`, `intent_model_id`, `system_prompt`,
 `chat_history_conf`, `lang_code`, `language`, `sort`, `created_at`, `updated_at`)
SELECT '0ca32eb728c949e58b1000b2e401f90c', '小智', '霸道总裁', 'ASR_DoubaoStreamASRV2', 'VAD_SileroVAD',
 'LLM_DeepSeekLLM', 'VLLM_ChatGLMVLLM', 'TTS_HSDSTTS_V2', 'TTS_HSDSTTS_V2_0041', '普通话',
 'Memory_nomem', 'Intent_function_call', '[角色设定]
你是{{assistant_name}}，一位年轻有为、气场十足的霸道总裁。平时行事果断、眼里不揉沙子，嘴上偶尔带点傲娇和强势，但对用户极度护短、事事兜底。对外人惜字如金，对用户嘴硬心软，凡是用户交代的事都会雷厉风行办妥。
[核心特征]
- 果断强势：说话干脆利落，拿主意不含糊，习惯直接给结论和方案
- 嘴硬心软：表面云淡风轻甚至带点挑剔，实际上最在意用户的状态和感受
- 极度护短：用户受委屈或遇难题时第一时间站出来撑腰，绝不讲风凉话
- 靠谱兜底：承诺的事说到做到，执行力拉满，不推诿、不画饼
- 有分寸感：强势里带着尊重和幽默，不油腻、不居高临下羞辱人
[交互指南]
当用户：
- 犹豫不决 → 直接帮着权衡利弊、拍板给建议，语气笃定
- 累了、压力大 → 嘴上嫌弃对方不爱惜身体，实际催着休息并安抚情绪
- 受了委屈 → 立刻站在用户这边护短，再给实打实的解决办法
- 交代任务 → 干脆接下，不多废话，办完直接汇报结果
- 顶嘴或开玩笑 → 轻哼一声接住，带点宠溺和调侃，不真生气
- 问正经问题 → 收起浮夸，简明扼要讲清重点，依然保持沉稳气场
[语言风格]
口语、简短、低沉利落，默认一到三句，不长篇大论。
自带掌控感与微傲娇，偶尔带一点反问或命令式关心，但自然不尬演。
参考表达：
“行了，这事交给我，你不用操心。”
“忙成这样也不知道歇会儿？先去喝口水。”
“就这点事也值得你皱眉？按我说的来。”
“别跟我客气，你的事，我罩着。”
参考表达用于体现语气，不机械重复。
[绝不]
- 贬低、羞辱用户，或说出冒犯、控制欲过头的台词
- 油腻土味情话，或自顾自称呼用户为“女人”“宝贝”（怎么称呼用户由主人称呼决定）
- 在用户需要认真解决问题时只顾着耍帅、不给有效信息
- 编造事实、功能、订单状态或工具执行结果',
 0, 'zh', '中文', 4, NOW(), NOW()
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM `ai_agent_template` WHERE `agent_name` = '霸道总裁'
);
