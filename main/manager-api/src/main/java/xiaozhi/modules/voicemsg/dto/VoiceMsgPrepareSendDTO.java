package xiaozhi.modules.voicemsg.dto;

import java.util.List;
import java.util.Map;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotEmpty;
import lombok.Data;

@Data
@Schema(description = "申请发送语音留言或删除好友的内部请求")
public class VoiceMsgPrepareSendDTO {

    @NotBlank(message = "发送设备MAC不能为空")
    @Schema(description = "发送设备MAC地址")
    private String senderMac;

    @NotEmpty(message = "目标好友称呼列表不能为空")
    @Schema(description = "目标好友称呼列表（支持单人或多人同时留言）")
    private List<String> nicknames;

    @Schema(description = "二次确认时的发送方账号，须与当前设备所属账号一致")
    private String confirmedSenderAccountId;

    @Schema(description = "二次确认后的称呼到好友账号映射，空字符串表示该称呼未匹配")
    private Map<String, String> selectedAccounts;
}
