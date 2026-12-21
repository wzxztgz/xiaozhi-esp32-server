package xiaozhi.modules.sys.dto;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

/**
 * 修改用户角色
 */
@Data
@Schema(description = "修改用户角色")
public class AdminChangeRoleDTO {

    @Schema(description = "附加角色，可多选，权限取并集；空数组表示普通用户。2普通管理员 3OTA管理员")
    @NotNull(message = "角色不能为空")
    private List<Integer> roleTypes;
}
