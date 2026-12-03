package xiaozhi.modules.voicemsg.dto;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import lombok.Data;

@Data
@Schema(description = "申请发送语音留言内部请求")
public class VoiceMsgPrepareSendDTO {

    @NotBlank(message = "发送设备MAC不能为空")
    @Schema(description = "发送设备MAC地址")
    private String senderMac;

    @NotEmpty(message = "目标好友称呼列表不能为空")
    @Schema(description = "目标好友称呼列表（支持单人或多人同时留言）")
    private List<String> nicknames;
}
