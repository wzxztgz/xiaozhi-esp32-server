package xiaozhi.modules.device.dto;

import java.io.Serializable;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import lombok.Data;

@Data
@Schema(description = "创建OTA固件发布草稿请求")
public class OtaReleaseCreateDTO implements Serializable {
    private static final long serialVersionUID = 1L;

    @Schema(description = "发布名称")
    @NotBlank(message = "发布名称不能为空")
    private String releaseName;

    @Schema(description = "固件类型/板型")
    @NotBlank(message = "固件类型不能为空")
    private String type;

    @Schema(description = "版本号")
    @NotBlank(message = "版本号不能为空")
    private String version;

    @Schema(description = "上传后的固件路径")
    @NotBlank(message = "固件文件路径不能为空")
    private String firmwarePath;

    @Schema(description = "备注/说明")
    private String remark;
}
