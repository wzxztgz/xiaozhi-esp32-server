package xiaozhi.modules.device.service;

import xiaozhi.modules.device.entity.OtaReleaseEntity;

/**
 * OTA 发布单投放后的通知扩展点。
 * 当前阶段默认使用空实现，仅保留事务提交后的调用点，不发送短信、不写通知表。
 */
public interface OtaReleaseNotifier {

    void onPublished(OtaReleaseEntity release);
}
