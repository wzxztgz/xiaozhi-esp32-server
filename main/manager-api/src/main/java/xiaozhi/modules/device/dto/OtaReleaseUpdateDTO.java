package xiaozhi.modules.device.dto;

import java.io.Serializable;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

@Data
@Schema(description = "更新OTA固件发布单信息请求")
public class OtaReleaseUpdateDTO implements Serializable {
    private static final long serialVersionUID = 1L;

    @Schema(description = "发布名称")
    private String releaseName;

    @Schema(description = "备注/说明")
    private String remark;
}
