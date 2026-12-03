package xiaozhi.modules.voicemsg.dto;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import lombok.Data;

@Data
@Schema(description = "加好友内部请求")
public class VoiceMsgAddFriendsDTO {

    @NotBlank(message = "发起设备MAC不能为空")
    @Schema(description = "发起设备MAC地址")
    private String callerMac;

    @NotEmpty(message = "目标设备MAC列表不能为空")
    @Schema(description = "待添加为好友的目标设备MAC地址列表")
    private List<String> macs;

    @Schema(description = "可选请求幂等编号")
    private String requestId;
}
