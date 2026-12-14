package xiaozhi.modules.voicecall.controller;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import io.swagger.v3.oas.annotations.Operation;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import xiaozhi.common.utils.Result;
import xiaozhi.modules.voicecall.dto.VoiceCallPrepareDTO;
import xiaozhi.modules.voicemsg.service.VoiceMsgService;
import xiaozhi.modules.voicemsg.vo.VoiceMsgPrepareSendVO;

@RestController
@RequestMapping("/device/voice-call")
@RequiredArgsConstructor
public class VoiceCallInternalController {

    private final VoiceMsgService voiceMsgService;

    @PostMapping("/calls/prepare")
    @Operation(summary = "根据口述称呼匹配好友并申请语聊呼叫")
    public Result<VoiceMsgPrepareSendVO> prepareCall(@Valid @RequestBody VoiceCallPrepareDTO dto) {
        return new Result<VoiceMsgPrepareSendVO>().ok(voiceMsgService.prepareCall(dto));
    }
}
