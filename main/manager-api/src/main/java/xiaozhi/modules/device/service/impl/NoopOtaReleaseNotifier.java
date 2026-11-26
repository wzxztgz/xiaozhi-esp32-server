package xiaozhi.modules.device.service.impl;

import org.springframework.stereotype.Component;

import lombok.extern.slf4j.Slf4j;
import xiaozhi.modules.device.entity.OtaReleaseEntity;
import xiaozhi.modules.device.service.OtaReleaseNotifier;

/**
 * 默认空通知实现：记录投放回调点，不读取 sms_ota_enabled，不调用短信平台。
 */
@Slf4j
@Component
public class NoopOtaReleaseNotifier implements OtaReleaseNotifier {

    @Override
    public void onPublished(OtaReleaseEntity release) {
        if (release == null) {
            return;
        }
        log.debug("OTA release published notifier hook invoked (noop): releaseId={}, type={}, version={}",
                release.getId(), release.getType(), release.getVersion());
    }
}
