package xiaozhi.modules.sys.dto;

import java.io.Serializable;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import lombok.Data;

/**
 * 使用注册手机号一键绑定请求（仍需短信验证）
 */
@Data
@Schema(description = "使用注册手机号绑定请求")
public class BindRegistrationMobileDTO implements Serializable {
    private static final long serialVersionUID = 1L;

    @Schema(description = "短信验证码")
    @NotBlank(message = "短信验证码不能为空")
    private String code;
}
