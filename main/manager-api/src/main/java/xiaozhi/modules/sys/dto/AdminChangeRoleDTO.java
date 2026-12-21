package xiaozhi.modules.sys.dto;

import org.hibernate.validator.constraints.Range;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

/**
 * 修改用户角色
 */
@Data
@Schema(description = "修改用户角色")
public class AdminChangeRoleDTO {

    @Schema(description = "角色 0普通用户 1超级管理员 2普通管理员 3OTA管理员")
    @NotNull(message = "角色不能为空")
    @Range(min = 0, max = 3, message = "角色类型无效")
    private Integer roleType;
}
