package xiaozhi.modules.voicemsg.controller;

import java.util.Enumeration;
import java.util.LinkedHashMap;
import java.util.Map;

import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RestController;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import xiaozhi.common.utils.Result;
import xiaozhi.modules.voicemsg.dto.VoiceMsgAddFriendsDTO;
import xiaozhi.modules.voicemsg.dto.VoiceMsgPrepareSendDTO;
import xiaozhi.modules.voicemsg.service.VoiceMsgService;
import xiaozhi.modules.voicemsg.vo.VoiceMsgAddFriendsVO;
import xiaozhi.modules.voicemsg.vo.VoiceMsgPrepareSendVO;

/**
 * 供 xiaozhi-server 调用的好友与语音留言内部接口（经 ServerSecretFilter 鉴权）
 */
@Slf4j
@RestController
@RequestMapping("/device/voice-msg")
@Tag(name = "语音留言内部接口")
@RequiredArgsConstructor
public class VoiceMsgInternalController {

    private final VoiceMsgService voiceMsgService;
    private final ObjectMapper objectMapper;

    @PostMapping("/friends/add")
    @Operation(summary = "根据设备上报MAC列表建立好友关系")
    public Result<VoiceMsgAddFriendsVO> addFriends(
            @Valid @RequestBody VoiceMsgAddFriendsDTO dto, HttpServletRequest request) {
        logIncoming(request, dto);
        Result<VoiceMsgAddFriendsVO> result = new Result<VoiceMsgAddFriendsVO>().ok(voiceMsgService.addFriends(dto));
        logOutgoing(request, result);
        return result;
    }

    @PostMapping("/messages/prepare")
    @Operation(summary = "根据口述昵称列表匹配好友并申请发送留言批次")
    public Result<VoiceMsgPrepareSendVO> prepareSendMessage(
            @Valid @RequestBody VoiceMsgPrepareSendDTO dto, HttpServletRequest request) {
        logIncoming(request, dto);
        Result<VoiceMsgPrepareSendVO> result = new Result<VoiceMsgPrepareSendVO>().ok(
                voiceMsgService.prepareSendMessage(dto));
        logOutgoing(request, result);
        return result;
    }

    @PostMapping("/friends/remove")
    @Operation(summary = "根据口述昵称匹配并在确认后删除一位好友")
    public Result<VoiceMsgPrepareSendVO> removeFriend(
            @Valid @RequestBody VoiceMsgPrepareSendDTO dto, HttpServletRequest request) {
        logIncoming(request, dto);
        Result<VoiceMsgPrepareSendVO> result = new Result<VoiceMsgPrepareSendVO>().ok(voiceMsgService.removeFriend(dto));
        logOutgoing(request, result);
        return result;
    }

    private void logIncoming(HttpServletRequest request, Object body) {
        log.info("voice_msg manager-api request: method={} uri={} query={} headers={} body={}",
                request.getMethod(), request.getRequestURI(), request.getQueryString(),
                headerMap(request), toJson(body));
    }

    private void logOutgoing(HttpServletRequest request, Object body) {
        log.info("voice_msg manager-api response: uri={} body={}", request.getRequestURI(), toJson(body));
    }

    private static Map<String, String> headerMap(HttpServletRequest request) {
        Map<String, String> headers = new LinkedHashMap<>();
        Enumeration<String> names = request.getHeaderNames();
        while (names != null && names.hasMoreElements()) {
            String name = names.nextElement();
            headers.put(name, request.getHeader(name));
        }
        return headers;
    }

    private String toJson(Object body) {
        try {
            return objectMapper.writeValueAsString(body);
        } catch (JsonProcessingException e) {
            return String.valueOf(body);
        }
    }
}
