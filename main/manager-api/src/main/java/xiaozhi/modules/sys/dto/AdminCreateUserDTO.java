package xiaozhi.modules.sys.dto;

import org.hibernate.validator.constraints.Range;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import lombok.Data;

/**
 * 超级管理员创建用户
 */
@Data
@Schema(description = "超级管理员创建用户")
public class AdminCreateUserDTO {

    @Schema(description = "用户名")
    @NotBlank(message = "用户名不能为空")
    @Size(max = 50, message = "用户名长度不能超过50")
    private String username;

    @Schema(description = "密码，须包含数字、大写和小写字母")
    @NotBlank(message = "密码不能为空")
    private String password;

    @Schema(description = "角色 0普通用户 1超级管理员 2普通管理员 3OTA管理员")
    @NotNull(message = "角色不能为空")
    @Range(min = 0, max = 3, message = "角色类型无效")
    private Integer roleType;
}
