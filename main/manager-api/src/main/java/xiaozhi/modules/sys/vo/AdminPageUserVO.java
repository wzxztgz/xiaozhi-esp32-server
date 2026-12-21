package xiaozhi.modules.sys.vo;

import java.util.Date;
import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

/**
 * 管理员分页展示用户的VO
 * @ zjy
 * 
 * @since 2025-3-25
 */
@Data
public class AdminPageUserVO {

    @Schema(description = "设备数量")
    private String deviceCount;

    @Schema(description = "用户名")
    private String username;

    @Schema(description = "绑定手机号码")
    private String mobile;

    @Schema(description = "是否开启OTA升级短信通知 0关闭 1开启")
    private Integer smsOtaEnabled;

    @Schema(description = "状态")
    private Integer status;

    @Schema(description = "拥有的角色，空表示普通用户：1超级管理员 2普通管理员 3OTA管理员")
    private List<Integer> roleTypes;

    @Schema(description = "账号类型 0普通账号 1语音绑定账号")
    private Integer accountType;

    @Schema(description = "是否允许登录 0禁止 1允许")
    private Integer allowLogin;

    @Schema(description = "用户id")
    private String userid;

    @Schema(description = "注册时间")
    private Date createDate;
}
