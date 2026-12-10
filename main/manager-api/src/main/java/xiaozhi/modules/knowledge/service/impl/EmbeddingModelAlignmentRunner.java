package xiaozhi.modules.knowledge.service.impl;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * Liquibase 完成后，把所有账户已有知识库的嵌入模型对齐到当前配置。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class EmbeddingModelAlignmentRunner implements ApplicationRunner {

    private final EmbeddingModelAlignmentService alignmentService;

    @Value("${xiaozhi.migration.embedding-model.enabled:true}")
    private boolean enabled;

    @Override
    public void run(ApplicationArguments args) {
        if (!enabled) {
            log.info("已有知识库嵌入模型对齐已关闭 (xiaozhi.migration.embedding-model.enabled=false)");
            return;
        }
        Thread thread = new Thread(this::align, "embedding-model-alignment");
        thread.setDaemon(false);
        thread.start();
    }

    private void align() {
        try {
            alignmentService.alignAll();
        } catch (Exception e) {
            log.error("已有知识库嵌入模型对齐失败，下次启动会继续", e);
        }
    }
}
