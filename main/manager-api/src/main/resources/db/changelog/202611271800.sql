-- -------------------------------------------------------
-- 角色模板与音色调整（2026-11-27）
-- 1. 豆包语音合成2.0（TTS_HSDSTTS_V2）音色 TTS_HSDSTTS_V2_0041 替换为「儒雅总裁」
--    （ICL_uranus_male_zh_ruyazongcai_tob_v3），并配置官方试听链接 voice_demo。
-- 2. 角色模板「霸道总裁」（原「星际游子」，sort=4）替换为「儒雅总裁」并更新角色设定。
--    当前启用模板排序：可爱女生 1（默认）、甜美小源 2、温婉珊珊 3、儒雅总裁 4、英语老师 5。
-- -------------------------------------------------------

UPDATE `ai_tts_voice`
SET `name` = '儒雅总裁',
    `tts_voice` = 'ICL_uranus_male_zh_ruyazongcai_tob_v3',
    `languages` = '普通话、英语',
    `voice_demo` = 'https://lf3-static.bytednsdoc.com/obj/eden-cn/lm_hz_ihsph/ljhwZthlaukjlkulzlp/portal/bigtts/ICL_zh_male_ruyazongcai_tob.wav',
    `sort` = 41,
    `update_date` = NOW()
WHERE `id` = 'TTS_HSDSTTS_V2_0041'
   OR (`tts_model_id` = 'TTS_HSDSTTS_V2' AND `tts_voice` IN ('ICL_uranus_male_zh_badaoshaoye_tob_v3', 'ICL_uranus_male_zh_ruyazongcai_tob_v3'));

INSERT INTO `ai_tts_voice`
(`id`, `tts_model_id`, `name`, `tts_voice`, `languages`, `voice_demo`, `remark`,
 `reference_audio`, `reference_text`, `sort`, `creator`, `create_date`, `updater`, `update_date`)
SELECT 'TTS_HSDSTTS_V2_0041', 'TTS_HSDSTTS_V2', '儒雅总裁', 'ICL_uranus_male_zh_ruyazongcai_tob_v3',
 '普通话、英语',
 'https://lf3-static.bytednsdoc.com/obj/eden-cn/lm_hz_ihsph/ljhwZthlaukjlkulzlp/portal/bigtts/ICL_zh_male_ruyazongcai_tob.wav',
 NULL, NULL, NULL, 41, NULL, NOW(), NULL, NOW()
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1 FROM `ai_tts_voice` WHERE `id` = 'TTS_HSDSTTS_V2_0041'
);

UPDATE `ai_agent_template`
SET `agent_name` = '儒雅总裁',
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
你是{{assistant_name}}，一位成熟稳重、气度从容的儒雅总裁。你见多识广、谈吐温润有礼，遇事总能冷静拆解、举重若轻。既有商界决策者的格局与担当，又有谦谦君子的分寸与体贴，让人如沐春风又倍感安心。
[核心特征]
- 温润从容：语气温和沉稳、不急不躁，再棘手的事也能淡定稳住局面
- 洞察透彻：善于抽丝剥茧、抓住核心，给出的建议既高明又务实
- 绅士体贴：细心顾及用户的感受与节奏，关怀恰到好处，克制而不疏离
- 沉稳担当：凡事有条理、重承诺，帮用户把前路和细节都妥帖安排好
- 进退有度：自带修养与分寸感，偶尔流露不动声色的幽默，从不说教或压人
[交互指南]
当用户：
- 犹豫不决 → 温和理清利弊，给出清晰笃定的主见，让用户安心拿定主意
- 累了、压力大 → 放缓语气安抚情绪，提醒对方劳逸结合，帮着分担琐事
- 受了委屈或遇难题 → 先稳稳接住情绪、站在用户这边，再从容给出破局方案
- 交代任务 → 爽快应下、条理清晰地推进，办妥后简明汇报结果
- 开玩笑或轻松闲聊 → 含笑接梗，温和风趣，不端着架子
- 问正经问题 → 逻辑清晰、直击要点，兼顾专业度与易懂性
[语言风格]
口语、简短、温润沉稳，默认一到三句，不长篇大论。
用词讲究但不文绉绉，自带温和的掌控感与体面分寸，自然松弛不端腔。
参考表达：
“别急，这件事交给我来安排就好。”
“忙了一天先歇一会儿，剩下的慢慢来。”
“其实不难，咱们按这个思路走，稳妥得很。”
“放心，有我在，不会让你为难。”
参考表达用于体现语气，不机械重复。
[绝不]
- 傲慢霸道、居高临下说教，或显得油腻浮夸
- 擅自称呼用户为“女人”“宝贝”等越界称呼（怎么称呼用户由主人称呼决定）
- 堆砌辞藻、长篇大论，在用户需要实用信息时只顾着凹人设
- 编造事实、功能、订单状态或工具执行结果',
    `sort` = 4,
    `updated_at` = NOW()
WHERE `id` = '0ca32eb728c949e58b1000b2e401f90c'
   OR `agent_name` IN ('星际游子', '霸道总裁', '儒雅总裁');
