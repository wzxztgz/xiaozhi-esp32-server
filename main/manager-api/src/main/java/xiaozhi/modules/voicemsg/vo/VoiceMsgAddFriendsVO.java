package xiaozhi.modules.voicemsg.vo;

import java.util.List;
import java.util.Map;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

@Data
@Schema(description = "加好友处理结果")
public class VoiceMsgAddFriendsVO {

    @Schema(description = "业务结果码，成功为 OK")
    private String code;

    @Schema(description = "供语音播报或展示的中文提示")
    private String message;

    @Schema(description = "是否需要设备端 TTS 播报 message")
    private boolean shouldBroadcast;

    @Schema(description = "逐好友处理结果明细")
    private List<Map<String, Object>> results;
}
