package xiaozhi.modules.config.controller;

import org.apache.commons.lang3.StringUtils;
import org.apache.shiro.authz.annotation.RequiresPermissions;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

import io.swagger.v3.oas.annotations.Operation;
import lombok.AllArgsConstructor;
import xiaozhi.common.constant.Constant;
import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.utils.Result;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.device.dto.VoiceActivationMacDTO;
import xiaozhi.modules.sys.service.SysParamsService;

@RestController
@AllArgsConstructor
public class CommonPromptController {
    private static final String ASSISTANT_NAME_VARIABLE = "{{assistant_name}}";
    private final SysParamsService sysParamsService;
    private final AgentService agentService;

    @GetMapping("/admin/params/common-prompt")
    @Operation(summary = "读取角色通用提示词")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<String> getCommonPrompt() {
        return new Result<String>().ok(readCommonPrompt());
    }

    @PutMapping(value = "/admin/params/common-prompt", consumes = MediaType.TEXT_PLAIN_VALUE)
    @Operation(summary = "保存角色通用提示词")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<String> updateCommonPrompt(@RequestBody(required = false) String content) {
        String prompt = StringUtils.stripToEmpty(content);
        if (prompt.length() > 2000) {
            return new Result<String>().error(HttpStatus.BAD_REQUEST.value(), "通用提示词最多 2000 字符");
        }
        int updated = sysParamsService.updateValueByCode(Constant.AGENT_COMMON_PROMPT, prompt);
        if (updated == 0 && !prompt.equals(sysParamsService.getValue(Constant.AGENT_COMMON_PROMPT, false))) {
            return new Result<String>().error(ErrorCode.PARAMS_GET_ERROR);
        }
        return new Result<String>().ok(prompt);
    }

    @PostMapping("/config/common-prompt")
    @Operation(summary = "获取角色通用提示词（语音服务每轮读取）")
    public Result<?> getCommonPromptForVoiceServer(@RequestBody(required = false) VoiceActivationMacDTO device) {
        String prompt = readCommonPrompt();
        // 兼容尚未发送设备信息的语音服务。
        if (device == null) {
            return new Result<String>().ok(prompt);
        }
        String assistantName = null;
        if (prompt.contains(ASSISTANT_NAME_VARIABLE)) {
            AgentEntity agent = agentService.getDefaultAgentByMacAddress(device.getMacAddress());
            assistantName = StringUtils.defaultIfBlank(agent == null ? null : agent.getAgentName(), "小智");
        }
        return new Result<VoicePrompt>().ok(new VoicePrompt(prompt, assistantName));
    }

    private String readCommonPrompt() {
        // 直接读取数据库，确保管理员保存后下一个请求拿到的就是最新内容。
        String prompt = sysParamsService.getValue(Constant.AGENT_COMMON_PROMPT, false);
        return StringUtils.defaultString(prompt);
    }

    public record VoicePrompt(String prompt, String assistantName) {
    }
}
