package xiaozhi.modules.voicemsg.controller;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import xiaozhi.common.utils.Result;
import xiaozhi.modules.voicemsg.dto.VoiceMsgAddFriendsDTO;
import xiaozhi.modules.voicemsg.dto.VoiceMsgPrepareSendDTO;
import xiaozhi.modules.voicemsg.service.VoiceMsgService;
import xiaozhi.modules.voicemsg.vo.VoiceMsgAddFriendsVO;
import xiaozhi.modules.voicemsg.vo.VoiceMsgPrepareSendVO;

/**
 * 供 xiaozhi-server 调用的好友与语音留言内部接口（经 ServerSecretFilter 鉴权）
 */
@RestController
@RequestMapping("/device/voice-msg")
@Tag(name = "语音留言内部接口")
@RequiredArgsConstructor
public class VoiceMsgInternalController {

    private final VoiceMsgService voiceMsgService;

    @PostMapping("/friends/add")
    @Operation(summary = "根据设备上报MAC列表建立好友关系")
    public Result<VoiceMsgAddFriendsVO> addFriends(@Valid @RequestBody VoiceMsgAddFriendsDTO dto) {
        return new Result<VoiceMsgAddFriendsVO>().ok(voiceMsgService.addFriends(dto));
    }

    @PostMapping("/messages/prepare")
    @Operation(summary = "根据口述昵称列表匹配好友并申请发送留言批次")
    public Result<VoiceMsgPrepareSendVO> prepareSendMessage(@Valid @RequestBody VoiceMsgPrepareSendDTO dto) {
        return new Result<VoiceMsgPrepareSendVO>().ok(voiceMsgService.prepareSendMessage(dto));
    }

    @PostMapping("/friends/remove")
    @Operation(summary = "根据口述昵称匹配并在确认后删除一位好友")
    public Result<VoiceMsgPrepareSendVO> removeFriend(@Valid @RequestBody VoiceMsgPrepareSendDTO dto) {
        return new Result<VoiceMsgPrepareSendVO>().ok(voiceMsgService.removeFriend(dto));
    }
}
