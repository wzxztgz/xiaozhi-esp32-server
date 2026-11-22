-- 智能体端到端语音厂商。空表示关闭，可选 tencent / doubao / qwen。
ALTER TABLE ai_agent ADD COLUMN e2e_provider VARCHAR(32) NULL COMMENT '端到端语音厂商：tencent/doubao/qwen，空为关闭';
