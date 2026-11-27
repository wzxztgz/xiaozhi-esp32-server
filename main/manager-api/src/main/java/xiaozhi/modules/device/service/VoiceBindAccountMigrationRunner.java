package xiaozhi.modules.device.service;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.ApplicationArguments;
import org.springframework.boot.ApplicationRunner;
import org.springframework.stereotype.Component;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;

/**
 * 应用启动后自动执行历史语音绑定数据的幂等迁移（在 Liquibase 表结构变更之后运行）。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class VoiceBindAccountMigrationRunner implements ApplicationRunner {

    private final VoiceBindAccountMigrationService migrationService;

    @Value("${xiaozhi.migration.voice-bind-account.enabled:true}")
    private boolean enabled;

    @Override
    public void run(ApplicationArguments args) {
        if (!enabled) {
            log.info("历史语音绑定数据迁移已关闭 (xiaozhi.migration.voice-bind-account.enabled=false)");
            return;
        }
        try {
            migrationService.migrateHistoricalVoiceBindAgents();
        } catch (Exception e) {
            log.error("历史语音绑定数据迁移执行异常，请排查日志后重启重试", e);
        }
    }
}
