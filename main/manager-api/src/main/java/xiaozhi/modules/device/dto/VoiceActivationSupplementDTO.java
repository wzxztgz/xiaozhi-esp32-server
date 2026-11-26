package xiaozhi.modules.device.dto;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import lombok.Data;

@Data
@Schema(description = "语音激活重新设置角色性格补充")
public class VoiceActivationSupplementDTO {
    @NotBlank(message = "设备MAC不能为空")
    private String macAddress;

    @Schema(description = "用户补充的角色设定，可空；空则清除原有补充")
    private String supplement;
}
