package xiaozhi.modules.device.vo;

import java.io.Serializable;
import java.util.ArrayList;
import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

@Data
@Schema(description = "OTA发布单按账号汇总升级进度")
public class OtaReleaseProgressVO implements Serializable {
    private static final long serialVersionUID = 1L;

    private String releaseId;
    private String releaseName;
    private String type;
    private String version;
    private String status;
    private String audienceType;
    private int totalTargetCount;
    private int totalUpgradedCount;
    private int totalPendingCount;
    private List<AccountProgressVO> accounts = new ArrayList<>();

    @Data
    @Schema(description = "单账号升级进度")
    public static class AccountProgressVO implements Serializable {
        private static final long serialVersionUID = 1L;

        private Long userId;
        private String username;
        private String maskedMobile;
        private int targetCount;
        private int upgradedCount;
        private int pendingCount;
    }
}
