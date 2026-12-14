package xiaozhi.modules.sys.dto;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.Min;
import lombok.Data;

/**
 * 管理员分页用户的参数DTO
 * 
 * @author zjy
 * @since 2025-3-21
 */
@Data
@Schema(description = "管理员分页用户的参数DTO")
public class AdminPageUserDTO {

    @Schema(description = "用户名")
    private String username;

    @Schema(description = "手机号码")
    private String mobile;

    @Schema(description = "用户 ID")
    private List<Long> userIds;

    @Schema(description = "账号类型 0普通账号 1语音绑定账号")
    private Integer accountType;

    @Schema(description = "是否允许登录 0禁止 1允许")
    private Integer allowLogin;

    @Schema(description = "页数")
    @Min(value = 0, message = "{sort.number}")
    private String page;

    @Schema(description = "显示列数")
    @Min(value = 0, message = "{sort.number}")
    private String limit;
}
