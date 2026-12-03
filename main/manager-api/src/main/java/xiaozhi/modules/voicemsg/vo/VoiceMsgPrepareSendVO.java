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

    @Schema(description = "留言业务服务返回的批次及单次 upload 授权，原样转发给设备端；失败时为 null")
    private Map<String, Object> data;
}
