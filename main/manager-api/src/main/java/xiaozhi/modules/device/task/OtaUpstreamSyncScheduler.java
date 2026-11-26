package xiaozhi.modules.device.task;

import org.apache.commons.lang3.StringUtils;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Component;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import xiaozhi.common.constant.Constant;
import xiaozhi.modules.device.service.OtaReleaseService;
import xiaozhi.modules.device.vo.OtaUpstreamSyncResultVO;
import xiaozhi.modules.sys.service.SysParamsService;

/**
 * 定时从上游清单同步新固件并生成发布草稿。
 * 仅在参数 ota.upstream_manifest_url 非空时执行。
 */
@Slf4j
@Component
@RequiredArgsConstructor
public class OtaUpstreamSyncScheduler {

    private final SysParamsService sysParamsService;
    private final OtaReleaseService otaReleaseService;

    @Scheduled(fixedDelayString = "${xiaozhi.ota.upstream-sync-interval-ms:3600000}",
            initialDelayString = "${xiaozhi.ota.upstream-sync-initial-delay-ms:120000}")
    public void syncUpstreamManifest() {
        try {
            String url = sysParamsService.getValue(Constant.OTA_UPSTREAM_MANIFEST_URL, true);
            if (StringUtils.isBlank(url) || "null".equalsIgnoreCase(url.trim())) {
                return;
            }
            OtaUpstreamSyncResultVO result = otaReleaseService.syncFromUpstream();
            log.info("OTA upstream sync completed: synced={}, skipped={}, failed={}",
                    result.getSyncedCount(), result.getSkippedCount(), result.getFailedCount());
        } catch (Exception e) {
            log.warn("OTA upstream scheduled sync failed: {}", e.getMessage());
        }
    }
}
