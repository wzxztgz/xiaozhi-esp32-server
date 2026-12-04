package xiaozhi.modules.device.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.List;
import java.util.Map;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.MockedStatic;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.web.client.RestTemplate;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.fasterxml.jackson.databind.ObjectMapper;

import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.common.redis.RedisUtils;
import xiaozhi.common.utils.MessageUtils;
import xiaozhi.modules.agent.dto.AgentCreateDTO;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.entity.AgentTemplateEntity;
import xiaozhi.modules.agent.service.AgentMcpAccessPointService;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.agent.service.AgentTemplateService;
import xiaozhi.modules.device.dao.DeviceDao;
import xiaozhi.modules.device.dto.VoiceActivationBindDTO;
import xiaozhi.modules.device.dto.VoiceActivationRoleDTO;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.device.service.impl.DeviceServiceImpl;
import xiaozhi.modules.device.vo.VoiceActivationBindVO;
import xiaozhi.modules.device.vo.VoiceActivationTemplateVO;
import xiaozhi.modules.sms.service.SmsGatewaySender;
import xiaozhi.modules.sms.service.VoiceSmsCodeService;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.enums.UserAccountTypeEnum;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.service.SysUserService;
import xiaozhi.modules.sys.service.SysUserUtilService;
import xiaozhi.modules.timbre.service.TimbreService;
import xiaozhi.modules.timbre.vo.TimbreDetailsVO;

@DisplayName("语音绑定按手机号动态建号与一智能体一设备约束测试")
class VoiceActivationDynamicAccountTest {

    private MockedStatic<MessageUtils> messageUtilsMock;

    @BeforeEach
    void setUp() {
        messageUtilsMock = mockStatic(MessageUtils.class);
        messageUtilsMock.when(() -> MessageUtils.getMessage(anyInt()))
                .thenAnswer(inv -> "err-" + inv.getArgument(0));
    }

    @AfterEach
    void tearDown() {
        if (messageUtilsMock != null) {
            messageUtilsMock.close();
        }
    }

    @Test
    @DisplayName("同一手机号多次语音绑定不同设备：复用同一账号且每次创建独立新智能体（1账号多智能体、1智能体1设备）")
    void samePhoneBindsTwoDevicesUnderSameAccountWithTwoIndependentAgents() {
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);
        VoiceSmsCodeService smsCodeService = mock(VoiceSmsCodeService.class);
        SysUserService sysUserService = mock(SysUserService.class);
        RedisUtils redisUtils = mock(RedisUtils.class);

        VoiceActivationService service = createVoiceActivationService(
                deviceService, agentService, smsCodeService, sysUserService, redisUtils);

        SysUserEntity dynamicOwner = new SysUserEntity();
        dynamicOwner.setId(5001L);
        dynamicOwner.setUsername("13800138000");
        dynamicOwner.setMobile("+8613800138000");
        dynamicOwner.setAccountType(UserAccountTypeEnum.VOICE_BIND.value());
        dynamicOwner.setStatus(1);
        dynamicOwner.setAllowLogin(0);

        when(redisUtils.get(anyString())).thenReturn(Map.of("phone", "13800138000"));
        when(sysUserService.findOrCreateVoiceBindUser("13800138000", true)).thenReturn(dynamicOwner);
        when(deviceService.geCodeByDeviceId("aa:bb:cc:dd:ee:01")).thenReturn("111111");
        when(deviceService.geCodeByDeviceId("aa:bb:cc:dd:ee:02")).thenReturn("222222");
        when(agentService.createAgentForUser(any(AgentCreateDTO.class), eq(5001L)))
                .thenReturn("agent-1", "agent-2");

        VoiceActivationBindDTO first = new VoiceActivationBindDTO();
        first.setMacAddress("aa:bb:cc:dd:ee:01");
        first.setPhone("13800138000");
        first.setCode("1234");
        VoiceActivationBindVO firstVo = service.bind(first);
        assertEquals("agent-1", firstVo.getAgentId());

        VoiceActivationBindDTO second = new VoiceActivationBindDTO();
        second.setMacAddress("aa:bb:cc:dd:ee:02");
        second.setPhone("13800138000");
        second.setCode("5678");
        VoiceActivationBindVO secondVo = service.bind(second);
        assertEquals("agent-2", secondVo.getAgentId());

        verify(agentService, times(2)).createAgentForUser(any(AgentCreateDTO.class), eq(5001L));
        verify(deviceService).activateDevice("agent-1", "111111", 5001L, "13800138000", "nickname");
        verify(deviceService).activateDevice("agent-2", "222222", 5001L, "13800138000", "nickname");
    }

    @Test
    @DisplayName("账号总开关停用（status=0）时语音绑定被拒绝且不创建智能体与设备")
    void disabledAccountRejectsVoiceBinding() {
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);
        VoiceSmsCodeService smsCodeService = mock(VoiceSmsCodeService.class);
        SysUserService sysUserService = mock(SysUserService.class);
        RedisUtils redisUtils = mock(RedisUtils.class);

        VoiceActivationService service = createVoiceActivationService(
                deviceService, agentService, smsCodeService, sysUserService, redisUtils);

        when(redisUtils.get(anyString())).thenReturn(Map.of("phone", "13800138000"));
        when(deviceService.geCodeByDeviceId("aa:bb:cc:dd:ee:01")).thenReturn("111111");
        RenException lockedEx = new RenException(ErrorCode.ACCOUNT_LOCK);
        when(sysUserService.findOrCreateVoiceBindUser("13800138000", true)).thenThrow(lockedEx);

        VoiceActivationBindDTO dto = new VoiceActivationBindDTO();
        dto.setMacAddress("aa:bb:cc:dd:ee:01");
        dto.setPhone("13800138000");
        dto.setCode("1234");

        RenException ex = assertThrows(RenException.class, () -> service.bind(dto));
        assertEquals(ErrorCode.ACCOUNT_LOCK, ex.getCode());
        verify(agentService, never()).createAgentForUser(any(), any());
        verify(deviceService, never()).activateDevice(any(), any(), any(), any(), any());
    }

    @Test
    @DisplayName("向已绑定设备的智能体重复绑定新设备会被 assertAgentHasNoDevice 拒绝")
    void activateDeviceRejectsSecondDeviceOnSameAgent() {
        DeviceDao deviceDao = mock(DeviceDao.class);
        when(deviceDao.selectCount(any(QueryWrapper.class))).thenReturn(1L);

        DeviceServiceImpl deviceService = new DeviceServiceImpl(
                deviceDao,
                mock(SysUserUtilService.class),
                mock(SysParamsService.class),
                mock(RedisUtils.class),
                mock(OtaReleaseService.class),
                mock(DeviceAddressBookService.class),
                mock(CellLocationService.class));
        ReflectionTestUtils.setField(deviceService, "baseDao", deviceDao);

        assertThrows(RenException.class,
                () -> deviceService.activateDevice("agent-occupied", "111111", 5001L, "13800138000", "nickname"));
        verify(deviceDao, never()).insert(any(DeviceEntity.class));
    }

    @Test
    @DisplayName("语音绑定与角色设定同步将主人称呼写入 ai_agent.owner_title 字段")
    void bindAndSaveRolePersistOwnerTitleOnAgent() {
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);
        AgentTemplateService templateService = mock(AgentTemplateService.class);
        VoiceSmsCodeService smsCodeService = mock(VoiceSmsCodeService.class);
        SysUserService sysUserService = mock(SysUserService.class);
        RedisUtils redisUtils = mock(RedisUtils.class);

        VoiceActivationService service = new VoiceActivationService(
                deviceService,
                agentService,
                templateService,
                mock(TimbreService.class),
                mock(AgentMcpAccessPointService.class),
                smsCodeService,
                mock(SmsGatewaySender.class),
                sysUserService,
                mock(SysParamsService.class),
                redisUtils,
                mock(RestTemplate.class),
                new ObjectMapper());

        SysUserEntity owner = new SysUserEntity();
        owner.setId(5001L);
        when(redisUtils.get(anyString())).thenReturn(Map.of("phone", "13800138000"));
        when(sysUserService.findOrCreateVoiceBindUser("13800138000", true)).thenReturn(owner);
        when(deviceService.geCodeByDeviceId("aa:bb:cc:dd:ee:03")).thenReturn("333333");
        when(agentService.createAgentForUser(any(AgentCreateDTO.class), eq(5001L))).thenReturn("agent-3");

        AgentEntity boundAgent = new AgentEntity();
        boundAgent.setId("agent-3");
        boundAgent.setSystemPrompt("我是{{assistant_name}}。");
        when(agentService.selectById("agent-3")).thenReturn(boundAgent);

        // 1. bind 时同步写入 ownerTitle
        VoiceActivationBindDTO bindDto = new VoiceActivationBindDTO();
        bindDto.setMacAddress("aa:bb:cc:dd:ee:03");
        bindDto.setPhone("13800138000");
        bindDto.setCode("1234");
        bindDto.setOwnerTitle("张先生");
        service.bind(bindDto);

        ArgumentCaptor<AgentEntity> bindCaptor = ArgumentCaptor.forClass(AgentEntity.class);
        verify(agentService).updateById(bindCaptor.capture());
        assertEquals("张先生", bindCaptor.getValue().getOwnerTitle());
        assertEquals("我是{{assistant_name}}。\n[主人称呼]\n请称呼用户为「{{owner_title}}」。",
                bindCaptor.getValue().getSystemPrompt());

        // 2. saveRole 重新设定时同步更新 ownerTitle
        DeviceEntity device = new DeviceEntity();
        device.setId("aa:bb:cc:dd:ee:03");
        device.setMacAddress("aa:bb:cc:dd:ee:03");
        device.setAgentId("agent-3");
        device.setOnboardingStatus("role");
        when(deviceService.getDeviceByMacAddress("aa:bb:cc:dd:ee:03")).thenReturn(device);

        AgentTemplateEntity template = new AgentTemplateEntity();
        template.setAgentName("幽默风趣");
        template.setSystemPrompt("我是幽默的{{assistant_name}}。");
        when(templateService.list(any(QueryWrapper.class))).thenReturn(List.of(template));

        VoiceActivationRoleDTO roleDto = new VoiceActivationRoleDTO();
        roleDto.setMacAddress("aa:bb:cc:dd:ee:03");
        roleDto.setOwnerTitle("老周");
        roleDto.setTemplateName("幽默风趣");
        service.saveRole(roleDto);

        assertEquals("老周", boundAgent.getOwnerTitle());
        assertEquals("我是幽默的{{assistant_name}}。\n[主人称呼]\n请称呼用户为「{{owner_title}}」。",
                boundAgent.getSystemPrompt());
    }

    @Test
    @DisplayName("语音绑定列出角色模板及保存霸道总裁时同步切换音色与语言")
    void roleTemplatesAndSaveRoleSwitchTimbreForOverbearingCeo() {
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);
        AgentTemplateService templateService = mock(AgentTemplateService.class);
        TimbreService timbreService = mock(TimbreService.class);

        VoiceActivationService service = new VoiceActivationService(
                deviceService,
                agentService,
                templateService,
                timbreService,
                mock(AgentMcpAccessPointService.class),
                mock(VoiceSmsCodeService.class),
                mock(SmsGatewaySender.class),
                mock(SysUserService.class),
                mock(SysParamsService.class),
                mock(RedisUtils.class),
                mock(RestTemplate.class),
                new ObjectMapper());

        DeviceEntity device = new DeviceEntity();
        device.setId("aa:bb:cc:dd:ee:04");
        device.setMacAddress("aa:bb:cc:dd:ee:04");
        device.setAgentId("agent-4");
        device.setOnboardingStatus("role");
        when(deviceService.getDeviceByMacAddress("aa:bb:cc:dd:ee:04")).thenReturn(device);

        AgentEntity agent = new AgentEntity();
        agent.setId("agent-4");
        agent.setTtsModelId("TTS_HSDSTTS_V2");
        agent.setTtsVoiceId("TTS_HSDSTTS_V2_0003");
        agent.setTtsLanguage("英语");
        when(agentService.selectById("agent-4")).thenReturn(agent);

        AgentTemplateEntity ceo = new AgentTemplateEntity();
        ceo.setAgentName("霸道总裁");
        ceo.setTtsModelId("TTS_HSDSTTS_V2");
        ceo.setTtsVoiceId("TTS_HSDSTTS_V2_0041");
        ceo.setTtsLanguage("普通话");
        ceo.setSystemPrompt("[角色设定]\n你是{{assistant_name}}，一位霸道总裁。");
        when(templateService.list(any(QueryWrapper.class))).thenReturn(List.of(ceo));

        TimbreDetailsVO timbre = new TimbreDetailsVO();
        timbre.setId("TTS_HSDSTTS_V2_0041");
        timbre.setTtsVoice("ICL_uranus_zh_male_badaozongcai_tob");
        when(timbreService.get("TTS_HSDSTTS_V2_0041")).thenReturn(timbre);

        List<VoiceActivationTemplateVO> templates = service.listRoleTemplates("aa:bb:cc:dd:ee:04");
        assertEquals(1, templates.size());
        assertEquals("霸道总裁", templates.get(0).getName());
        assertEquals("ICL_uranus_zh_male_badaozongcai_tob", templates.get(0).getVoice());

        VoiceActivationRoleDTO roleDto = new VoiceActivationRoleDTO();
        roleDto.setMacAddress("aa:bb:cc:dd:ee:04");
        roleDto.setOwnerTitle("老板");
        roleDto.setTemplateName("霸道总裁");
        service.saveRole(roleDto);

        assertEquals("TTS_HSDSTTS_V2", agent.getTtsModelId());
        assertEquals("TTS_HSDSTTS_V2_0041", agent.getTtsVoiceId());
        assertEquals("普通话", agent.getTtsLanguage());
    }

    private VoiceActivationService createVoiceActivationService(
            DeviceService deviceService,
            AgentService agentService,
            VoiceSmsCodeService smsCodeService,
            SysUserService sysUserService,
            RedisUtils redisUtils) {
        return new VoiceActivationService(
                deviceService,
                agentService,
                mock(AgentTemplateService.class),
                mock(TimbreService.class),
                mock(AgentMcpAccessPointService.class),
                smsCodeService,
                mock(SmsGatewaySender.class),
                sysUserService,
                mock(SysParamsService.class),
                redisUtils,
                mock(RestTemplate.class),
                new ObjectMapper());
    }
}
