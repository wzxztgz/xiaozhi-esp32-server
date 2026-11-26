package xiaozhi.modules.sys.dto;

import java.io.Serializable;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import lombok.Data;

/**
 * 账号绑定/换绑手机号请求
 */
@Data
@Schema(description = "账号绑定手机号请求")
public class BindMobileDTO implements Serializable {
    private static final long serialVersionUID = 1L;

    @Schema(description = "手机号（带国际区号，如 +8613800138000）")
    @NotBlank(message = "手机号不能为空")
    private String mobile;

    @Schema(description = "短信验证码")
    @NotBlank(message = "短信验证码不能为空")
    private String code;
}
