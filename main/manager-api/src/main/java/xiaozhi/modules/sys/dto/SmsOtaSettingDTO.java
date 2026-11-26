package xiaozhi.modules.sys.dto;

import java.io.Serializable;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

/**
 * 账号 OTA 升级短信开关设置请求
 */
@Data
@Schema(description = "OTA升级短信开关设置请求")
public class SmsOtaSettingDTO implements Serializable {
    private static final long serialVersionUID = 1L;

    @Schema(description = "是否开启OTA升级短信通知：0关闭 1开启")
    @NotNull(message = "开关状态不能为空")
    private Integer smsOtaEnabled;
}
