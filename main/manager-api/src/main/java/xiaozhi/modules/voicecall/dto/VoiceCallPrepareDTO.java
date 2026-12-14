package xiaozhi.modules.voicecall.dto;

import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.Pattern;
import lombok.Getter;
import lombok.Setter;
import xiaozhi.modules.voicemsg.dto.VoiceMsgPrepareSendDTO;

@Getter
@Setter
public class VoiceCallPrepareDTO extends VoiceMsgPrepareSendDTO {

    @NotBlank
    @Pattern(regexp = "[A-Za-z0-9._-]{1,80}")
    private String requestId;
}
