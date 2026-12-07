package xiaozhi.modules.voicemsg.vo;

import java.util.Map;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

@Data
@Schema(description = "申请发送留言处理结果")
public class VoiceMsgPrepareSendVO {

    @Schema(description = "业务结果码，至少一个目标通过时为 OK")
    private String code;

    @Schema(description = "供 TTS 播报的中文提示")
    private String message;

    @Schema(description = "是否需要 TTS 播报 message")
    private boolean shouldBroadcast;

    @Schema(description = "留言批次及 upload 授权，或仅供语音服务处理的待确认候选")
    private Map<String, Object> data;
}
