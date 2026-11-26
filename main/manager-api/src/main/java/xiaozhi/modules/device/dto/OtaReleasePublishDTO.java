package xiaozhi.modules.device.dto;

import java.io.Serializable;
import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

@Data
@Schema(description = "投放OTA固件发布单请求")
public class OtaReleasePublishDTO implements Serializable {
    private static final long serialVersionUID = 1L;

    @Schema(description = "受众类型: all（全部账号）或 users（指定账号）")
    private String audienceType;

    @Schema(description = "指定账号ID列表（audienceType=users时必填）")
    private List<Long> userIds;
}
