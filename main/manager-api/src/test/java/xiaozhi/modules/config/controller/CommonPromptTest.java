package xiaozhi.modules.config.controller;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.post;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.put;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import java.nio.charset.StandardCharsets;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;

import org.apache.shiro.authz.annotation.RequiresPermissions;
import org.junit.jupiter.api.Test;
import org.springframework.http.MediaType;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;

import xiaozhi.common.constant.Constant;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.device.service.DeviceService;
import xiaozhi.modules.sys.service.SysParamsService;

class CommonPromptTest {
    @Test
    void savesMultilineTextAndServesTheLatestValueToVoiceServers() throws Exception {
        SysParamsService params = mock(SysParamsService.class);
        AtomicReference<String> stored = new AtomicReference<>("");
        when(params.getValue(Constant.AGENT_COMMON_PROMPT, false)).thenAnswer(call -> stored.get());
        when(params.getValues(Constant.AGENT_COMMON_PROMPT, Constant.AGENT_COMMON_PROMPT_EXCLUDED_USER_IDS))
                .thenAnswer(call -> Map.of(Constant.AGENT_COMMON_PROMPT, stored.get()));
        when(params.updateValueByCode(eq(Constant.AGENT_COMMON_PROMPT), anyString())).thenAnswer(call -> {
            stored.set(call.getArgument(1));
            return 1;
        });
        var mvc = MockMvcBuilders.standaloneSetup(
                new CommonPromptController(params, mock(AgentService.class), mock(DeviceService.class))).build();
        var text = "请遵循以下规则\n<rules>不要照读链接</rules>";

        mvc.perform(put("/admin/params/common-prompt")
                .contentType(new MediaType("text", "plain", StandardCharsets.UTF_8))
                .content(text))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data").value(text));
        mvc.perform(get("/admin/params/common-prompt"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data").value(text));
        mvc.perform(post("/config/common-prompt"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data").value(text));

        mvc.perform(put("/admin/params/common-prompt").contentType(MediaType.TEXT_PLAIN))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data").value(""));
        mvc.perform(post("/config/common-prompt"))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data").value(""));
    }

    @Test
    void readsTheCurrentNicknameOnlyWhenThePromptUsesIt() throws Exception {
        var params = mock(SysParamsService.class);
        var agents = mock(AgentService.class);
        var mvc = MockMvcBuilders.standaloneSetup(
                new CommonPromptController(params, agents, mock(DeviceService.class))).build();
        String mac = "00:11:22:33:44:55";
        var request = post("/config/common-prompt").contentType(MediaType.APPLICATION_JSON)
                .content("{\"macAddress\":\"" + mac + "\"}");

        when(params.getValues(Constant.AGENT_COMMON_PROMPT, Constant.AGENT_COMMON_PROMPT_EXCLUDED_USER_IDS))
                .thenReturn(Map.of(Constant.AGENT_COMMON_PROMPT, "按用户需求回答"));
        mvc.perform(request).andExpect(jsonPath("$.data.prompt").value("按用户需求回答"));
        verifyNoInteractions(agents);

        String template = "你叫「{{assistant_name}}」";
        when(params.getValue(Constant.AGENT_COMMON_PROMPT, false)).thenReturn(template);
        when(params.getValues(Constant.AGENT_COMMON_PROMPT, Constant.AGENT_COMMON_PROMPT_EXCLUDED_USER_IDS))
                .thenReturn(Map.of(Constant.AGENT_COMMON_PROMPT, template));
        var agent = new AgentEntity();
        agent.setAgentName("小云");
        when(agents.getDefaultAgentByMacAddress(mac)).thenReturn(agent);
        mvc.perform(request).andExpect(jsonPath("$.data.prompt").value(template))
                .andExpect(jsonPath("$.data.assistantName").value("小云"));
        agent.setAgentName("小雨");
        mvc.perform(request).andExpect(jsonPath("$.data.assistantName").value("小雨"));
        agent.setAgentName(" ");
        mvc.perform(request).andExpect(jsonPath("$.data.assistantName").value("小智"));
        mvc.perform(get("/admin/params/common-prompt"))
                .andExpect(jsonPath("$.data").value(template));
    }

    @Test
    void suppressesThePromptForTheDeviceOwnersInTheExclusionList() throws Exception {
        var params = mock(SysParamsService.class);
        var devices = mock(DeviceService.class);
        var mvc = MockMvcBuilders.standaloneSetup(
                new CommonPromptController(params, mock(AgentService.class), devices)).build();
        String mac = "00:11:22:33:44:55";
        var request = post("/config/common-prompt").contentType(MediaType.APPLICATION_JSON)
                .content("{\"macAddress\":\"" + mac + "\"}");

        String prompt = "Shared instructions";
        String excludedIds = "42,9007199254740993";
        when(params.updateValueByCode(Constant.AGENT_COMMON_PROMPT, prompt)).thenReturn(1);
        when(params.updateValueByCode(Constant.AGENT_COMMON_PROMPT_EXCLUDED_USER_IDS, excludedIds)).thenReturn(1);
        mvc.perform(put("/admin/params/common-prompt/settings").contentType(MediaType.APPLICATION_JSON)
                .content("{\"prompt\":\"Shared instructions\",\"excludedUserIds\":\" 42,9007199254740993,42 \"}"))
                .andExpect(jsonPath("$.code").value(0))
                .andExpect(jsonPath("$.data.excludedUserIds").value(excludedIds));

        when(params.getValues(Constant.AGENT_COMMON_PROMPT, Constant.AGENT_COMMON_PROMPT_EXCLUDED_USER_IDS))
                .thenReturn(Map.of(Constant.AGENT_COMMON_PROMPT, prompt,
                        Constant.AGENT_COMMON_PROMPT_EXCLUDED_USER_IDS, excludedIds));
        var device = new DeviceEntity();
        device.setUserId(9007199254740993L);
        when(devices.getDeviceByMacAddress(mac)).thenReturn(device);
        mvc.perform(request).andExpect(jsonPath("$.data.prompt").value(""));

        device.setUserId(2L);
        mvc.perform(request).andExpect(jsonPath("$.data.prompt").value(prompt));
        device.setUserId(42L);
        when(params.getValues(Constant.AGENT_COMMON_PROMPT, Constant.AGENT_COMMON_PROMPT_EXCLUDED_USER_IDS))
                .thenReturn(Map.of(Constant.AGENT_COMMON_PROMPT, prompt,
                        Constant.AGENT_COMMON_PROMPT_EXCLUDED_USER_IDS, ""));
        mvc.perform(request).andExpect(jsonPath("$.data.prompt").value(prompt));
    }

    @Test
    void requiresAdministratorPermissionAndRejectsOversizedText() throws Exception {
        String[] permission = {"sys:role:superAdmin"};
        assertArrayEquals(permission, CommonPromptController.class.getMethod("getCommonPrompt")
                .getAnnotation(RequiresPermissions.class).value());
        assertArrayEquals(permission, CommonPromptController.class.getMethod("updateCommonPrompt", String.class)
                .getAnnotation(RequiresPermissions.class).value());

        SysParamsService params = mock(SysParamsService.class);
        assertArrayEquals(permission, CommonPromptController.class.getMethod("getSettings")
                .getAnnotation(RequiresPermissions.class).value());
        assertArrayEquals(permission,
                CommonPromptController.class.getMethod("saveSettings", CommonPromptController.PromptSettings.class)
                        .getAnnotation(RequiresPermissions.class).value());
        var mvc = MockMvcBuilders.standaloneSetup(
                new CommonPromptController(params, mock(AgentService.class), mock(DeviceService.class))).build();
        mvc.perform(put("/admin/params/common-prompt").contentType(MediaType.TEXT_PLAIN)
                .content("x".repeat(2001)))
                .andExpect(jsonPath("$.code").value(400));
        verifyNoInteractions(params);
    }
}
