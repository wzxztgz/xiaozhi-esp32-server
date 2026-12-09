package xiaozhi.modules.agent.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyCollection;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.List;
import java.util.concurrent.Executor;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.MockedStatic;
import org.springframework.test.util.ReflectionTestUtils;
import org.springframework.transaction.support.TransactionTemplate;
import org.springframework.web.client.RestTemplate;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;

import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.common.redis.RedisUtils;
import xiaozhi.common.user.UserDetail;
import xiaozhi.common.utils.MessageUtils;
import xiaozhi.modules.agent.controller.AgentController;
import xiaozhi.modules.agent.dao.AgentDao;
import xiaozhi.modules.agent.dao.AgentTagDao;
import xiaozhi.modules.agent.dao.AgentVoicePrintDao;
import xiaozhi.modules.agent.dto.AgentDTO;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.entity.AgentVoicePrintEntity;
import xiaozhi.modules.agent.service.AgentChatAudioService;
import xiaozhi.modules.agent.service.AgentChatHistoryService;
import xiaozhi.modules.agent.service.AgentChatSummaryService;
import xiaozhi.modules.agent.service.AgentContextProviderService;
import xiaozhi.modules.agent.service.AgentPluginMappingService;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.agent.service.AgentSnapshotService;
import xiaozhi.modules.agent.service.AgentTagService;
import xiaozhi.modules.agent.service.AgentTemplateService;
import xiaozhi.modules.agent.vo.AgentVoicePrintVO;
import xiaozhi.modules.correctword.service.CorrectWordFileService;
import xiaozhi.modules.device.controller.DeviceController;
import xiaozhi.modules.device.dao.DeviceDao;
import xiaozhi.modules.device.dto.DeviceManualAddDTO;
import xiaozhi.modules.device.dto.DeviceUpdateDTO;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.device.service.CellLocationService;
import xiaozhi.modules.device.service.DeviceAddressBookService;
import xiaozhi.modules.device.service.DeviceService;
import xiaozhi.modules.device.service.OtaReleaseService;
import xiaozhi.modules.device.service.impl.DeviceServiceImpl;
import xiaozhi.modules.model.service.ModelConfigService;
import xiaozhi.modules.model.service.ModelProviderService;
import xiaozhi.modules.security.user.SecurityUser;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.enums.UserRoleTypeEnum;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.service.SysUserUtilService;
import xiaozhi.modules.timbre.service.TimbreService;

@DisplayName("超管全量管理智能体/设备/声纹与普通用户隔离测试")
class SuperAdminAgentAndDevicePermissionTest {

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
    @DisplayName("AgentController.getUserAgents：超管支持全量/按账号筛选，普通用户强制限定自身")
    void agentControllerAppliesSuperAdminFilterAndNormalUserIsolation() {
        AgentService agentService = mock(AgentService.class);
        AgentController controller = new AgentController(
                agentService,
                mock(AgentChatHistoryService.class),
                mock(AgentChatAudioService.class),
                mock(AgentChatSummaryService.class),
                mock(RedisUtils.class),
                mock(AgentTagService.class));

        when(agentService.getUserAgents(any(), any(), any())).thenReturn(List.of());

        try (MockedStatic<SecurityUser> sec = mockStatic(SecurityUser.class)) {
            sec.when(SecurityUser::getUser).thenReturn(superAdminDetail(1L));
            controller.getUserAgents(null, "name", null);
            verify(agentService).getUserAgents(null, null, "name");

            controller.getUserAgents("138", "name", 200L);
            verify(agentService).getUserAgents(200L, "138", "name");

            sec.when(SecurityUser::getUser).thenReturn(normalUserDetail(100L));
            controller.getUserAgents(null, "name", 200L);
            verify(agentService).getUserAgents(100L, null, "name");
        }
    }

    @Test
    @DisplayName("AgentServiceImpl.getUserAgents 填充所属账号信息，设备无手机号时回退账号手机号")
    void agentServicePopulatesOwnerMetadataAndMobileFallback() {
        AgentDao agentDao = mock(AgentDao.class);
        AgentTagDao agentTagDao = mock(AgentTagDao.class);
        TimbreService timbreService = mock(TimbreService.class);
        ModelConfigService modelConfigService = mock(ModelConfigService.class);
        RedisUtils redisUtils = mock(RedisUtils.class);
        DeviceService deviceService = mock(DeviceService.class);
        SysUserDao sysUserDao = mock(SysUserDao.class);

        AgentEntity entity = new AgentEntity();
        entity.setId("agent-9");
        entity.setAgentName("小智助手");
        entity.setUserId(200L);

        SysUserEntity owner = new SysUserEntity();
        owner.setId(200L);
        owner.setUsername("13800138000");
        owner.setMobile("+8613800138000");

        when(agentDao.selectList(any(QueryWrapper.class))).thenReturn(List.of(entity));
        when(sysUserDao.selectBatchIds(anyCollection())).thenReturn(List.of(owner));
        when(deviceService.listByAgentId("agent-9")).thenReturn(List.of());
        when(agentTagDao.selectByAgentId("agent-9")).thenReturn(List.of());

        AgentServiceImpl service = new AgentServiceImpl(
                agentDao, agentTagDao, timbreService, modelConfigService, redisUtils,
                deviceService, mock(AgentPluginMappingService.class), mock(AgentChatHistoryService.class),
                mock(AgentTemplateService.class), mock(ModelProviderService.class),
                mock(AgentContextProviderService.class), mock(AgentTagService.class),
                mock(CorrectWordFileService.class), mock(AgentSnapshotService.class),
                sysUserDao);
        ReflectionTestUtils.setField(service, "baseDao", agentDao);

        List<AgentDTO> list = service.getUserAgents(null, null, "name");
        assertEquals(1, list.size());
        AgentDTO dto = list.get(0);
        assertEquals(200L, dto.getUserId());
        assertEquals("13800138000", dto.getOwnerUsername());
        assertEquals("+8613800138000", dto.getOwnerMobile());
        assertEquals("+8613800138000", dto.getPhone());
    }

    @Test
    @DisplayName("DeviceServiceImpl 与 DeviceController：超管可管理他人智能体的绑定设备，普通用户无权跨账号操作")
    void deviceOperationsAllowSuperAdminAndIsolateNormalUser() {
        DeviceDao deviceDao = mock(DeviceDao.class);
        AgentDao agentDao = mock(AgentDao.class);
        RedisUtils redisUtils = mock(RedisUtils.class);
        DeviceAddressBookService addressBookService = mock(DeviceAddressBookService.class);

        DeviceServiceImpl deviceService = new DeviceServiceImpl(
                deviceDao,
                mock(SysUserUtilService.class),
                mock(SysParamsService.class),
                redisUtils,
                mock(OtaReleaseService.class),
                addressBookService,
                mock(CellLocationService.class),
                agentDao);
        ReflectionTestUtils.setField(deviceService, "baseDao", deviceDao);

        AgentEntity otherUserAgent = new AgentEntity();
        otherUserAgent.setId("agent-200");
        otherUserAgent.setUserId(200L);
        when(agentDao.selectById("agent-200")).thenReturn(otherUserAgent);
        when(deviceDao.selectOne(any(QueryWrapper.class))).thenReturn(null);
        when(deviceDao.selectCount(any(QueryWrapper.class))).thenReturn(0L);

        DeviceManualAddDTO addDTO = new DeviceManualAddDTO();
        addDTO.setAgentId("agent-200");
        addDTO.setMacAddress("aa:bb:cc:dd:ee:99");
        addDTO.setBoard("esp32");
        addDTO.setAppVersion("1.0.0");

        try (MockedStatic<SecurityUser> sec = mockStatic(SecurityUser.class)) {
            // 1. 普通用户不能向他人智能体手动加设备
            sec.when(SecurityUser::getUser).thenReturn(normalUserDetail(100L));
            RenException ex = assertThrows(RenException.class,
                    () -> deviceService.manualAddDevice(100L, addDTO));
            assertEquals(ErrorCode.NO_PERMISSION, ex.getCode());
            verify(deviceDao, never()).insert(any(DeviceEntity.class));

            // 2. 超管向他人智能体手动加设备，设备 userId 归属目标智能体所属账号 200L，creator 记录操作人 1L
            sec.when(SecurityUser::getUser).thenReturn(superAdminDetail(1L));
            deviceService.manualAddDevice(1L, addDTO);

            ArgumentCaptor<DeviceEntity> deviceCaptor = ArgumentCaptor.forClass(DeviceEntity.class);
            verify(deviceDao).insert(deviceCaptor.capture());
            assertEquals(200L, deviceCaptor.getValue().getUserId());
            assertEquals(1L, deviceCaptor.getValue().getCreator());

            // 3. 超管可解绑他人设备
            DeviceEntity boundDevice = new DeviceEntity();
            boundDevice.setId("dev-200");
            boundDevice.setUserId(200L);
            boundDevice.setAgentId("agent-200");
            boundDevice.setMacAddress("aa:bb:cc:dd:ee:99");
            when(deviceDao.selectById("dev-200")).thenReturn(boundDevice);
            deviceService.unbindDevice(1L, "dev-200");
            verify(deviceDao).delete(any(UpdateWrapper.class));
            verify(addressBookService).deleteByMacAddresses(List.of("aa:bb:cc:dd:ee:99"));

            // 4. DeviceController.updateDeviceInfo 允许超管修改他人设备，拒绝普通用户修改
            DeviceService mockDeviceService = mock(DeviceService.class);
            when(mockDeviceService.selectById("dev-200")).thenReturn(boundDevice);
            when(mockDeviceService.updateById(any(DeviceEntity.class))).thenReturn(true);
            DeviceController deviceController = new DeviceController(
                    mockDeviceService, addressBookService, redisUtils, mock(SysParamsService.class));

            DeviceUpdateDTO updateDTO = new DeviceUpdateDTO();
            updateDTO.setAlias("客厅设备");
            assertEquals(0, deviceController.updateDeviceInfo("dev-200", updateDTO).getCode());

            sec.when(SecurityUser::getUser).thenReturn(normalUserDetail(100L));
            assertEquals(500, deviceController.updateDeviceInfo("dev-200", updateDTO).getCode());
        }
    }

    @Test
    @DisplayName("AgentVoicePrintServiceImpl：超管可查看任意账号智能体声纹，普通用户跨账号被拦截")
    void voicePrintListAllowsSuperAdminAndIsolatesNormalUser() {
        AgentVoicePrintDao vpDao = mock(AgentVoicePrintDao.class);
        AgentDao agentDao = mock(AgentDao.class);

        AgentEntity otherAgent = new AgentEntity();
        otherAgent.setId("agent-200");
        otherAgent.setUserId(200L);
        when(agentDao.selectById("agent-200")).thenReturn(otherAgent);

        AgentVoicePrintEntity vp = new AgentVoicePrintEntity();
        vp.setId("vp-1");
        vp.setAgentId("agent-200");
        vp.setSourceName("张三");
        vp.setCreator(200L);
        when(vpDao.selectList(any(LambdaQueryWrapper.class))).thenReturn(List.of(vp));

        AgentVoicePrintServiceImpl service = new AgentVoicePrintServiceImpl(
                mock(AgentChatAudioService.class),
                mock(RestTemplate.class),
                mock(SysParamsService.class),
                mock(AgentChatHistoryService.class),
                mock(TransactionTemplate.class),
                mock(Executor.class),
                agentDao);
        ReflectionTestUtils.setField(service, "baseMapper", vpDao);

        try (MockedStatic<SecurityUser> sec = mockStatic(SecurityUser.class)) {
            sec.when(SecurityUser::getUser).thenReturn(superAdminDetail(1L));
            List<AgentVoicePrintVO> adminList = service.list(1L, "agent-200");
            assertEquals(1, adminList.size());
            assertNotNull(adminList.get(0));
            assertEquals("张三", adminList.get(0).getSourceName());

            sec.when(SecurityUser::getUser).thenReturn(normalUserDetail(100L));
            List<AgentVoicePrintVO> unauthorizedList = service.list(100L, "agent-200");
            assertTrue(unauthorizedList.isEmpty());
        }
    }

    @Test
    @DisplayName("根据 MAC 地址查询主人称呼：优先读 owner_title 字段，缺失时从 system_prompt 兜底，并遵循权限校验")
    void getOwnerTitleByMacAddressReadsFieldWithPromptFallbackAndPermissions() {
        AgentDao agentDao = mock(AgentDao.class);
        AgentServiceImpl service = new AgentServiceImpl(
                agentDao, mock(AgentTagDao.class), mock(TimbreService.class), mock(ModelConfigService.class),
                mock(RedisUtils.class), mock(DeviceService.class), mock(AgentPluginMappingService.class),
                mock(AgentChatHistoryService.class), mock(AgentTemplateService.class),
                mock(ModelProviderService.class), mock(AgentContextProviderService.class),
                mock(AgentTagService.class), mock(CorrectWordFileService.class),
                mock(AgentSnapshotService.class), mock(SysUserDao.class));

        AgentEntity withColumn = new AgentEntity();
        withColumn.setId("a1");
        withColumn.setUserId(200L);
        withColumn.setOwnerTitle("老板");
        withColumn.setSystemPrompt("默认设定");
        when(agentDao.getDefaultAgentByMacAddress("aa:bb:cc:dd:ee:01")).thenReturn(withColumn);

        AgentEntity legacyPromptOnly = new AgentEntity();
        legacyPromptOnly.setId("a2");
        legacyPromptOnly.setUserId(200L);
        legacyPromptOnly.setSystemPrompt("默认设定\n[主人称呼]\n请称呼用户为「张女士」。");
        when(agentDao.getDefaultAgentByMacAddress("aa:bb:cc:dd:ee:02")).thenReturn(legacyPromptOnly);

        assertEquals("老板", service.getOwnerTitleByMacAddress(" aa:bb:cc:dd:ee:01 "));
        assertEquals("张女士", service.getOwnerTitleByMacAddress("aa:bb:cc:dd:ee:02"));

        try (MockedStatic<SecurityUser> sec = mockStatic(SecurityUser.class)) {
            sec.when(SecurityUser::getUser).thenReturn(normalUserDetail(200L));
            assertEquals("老板", service.getOwnerTitleByMacAddress("aa:bb:cc:dd:ee:01", 200L));

            sec.when(SecurityUser::getUser).thenReturn(superAdminDetail(1L));
            assertEquals("老板", service.getOwnerTitleByMacAddress("aa:bb:cc:dd:ee:01", 1L));

            sec.when(SecurityUser::getUser).thenReturn(normalUserDetail(100L));
            RenException ex = assertThrows(RenException.class,
                    () -> service.getOwnerTitleByMacAddress("aa:bb:cc:dd:ee:01", 100L));
            assertEquals(ErrorCode.NO_PERMISSION, ex.getCode());
        }
    }

    @Test
    @DisplayName("ConfigService 与 ConfigController 按 MAC 地址查询主人称呼")
    void configEndpointReturnsOwnerTitleByMacAddress() {
        xiaozhi.modules.agent.service.AgentService agentService = mock(xiaozhi.modules.agent.service.AgentService.class);
        when(agentService.getOwnerTitleByMacAddress("aa:bb:cc:dd:ee:99")).thenReturn("王先生");

        xiaozhi.modules.config.service.impl.ConfigServiceImpl configService = new xiaozhi.modules.config.service.impl.ConfigServiceImpl(
                mock(xiaozhi.modules.sys.service.SysParamsService.class),
                mock(DeviceService.class),
                mock(ModelConfigService.class),
                agentService,
                mock(AgentTemplateService.class),
                mock(RedisUtils.class),
                mock(TimbreService.class),
                mock(AgentPluginMappingService.class),
                mock(xiaozhi.modules.agent.service.AgentMcpAccessPointService.class),
                mock(AgentContextProviderService.class),
                mock(xiaozhi.modules.voiceclone.service.VoiceCloneService.class),
                mock(AgentVoicePrintDao.class),
                mock(CorrectWordFileService.class));

        xiaozhi.modules.config.controller.ConfigController controller =
                new xiaozhi.modules.config.controller.ConfigController(configService, mock(DeviceService.class));
        xiaozhi.modules.device.dto.VoiceActivationMacDTO dto = new xiaozhi.modules.device.dto.VoiceActivationMacDTO();
        dto.setMacAddress("aa:bb:cc:dd:ee:99");

        xiaozhi.common.utils.Result<String> result = controller.getOwnerTitle(dto);
        assertEquals(0, result.getCode());
        assertEquals("王先生", result.getData());
    }

    @Test
    @DisplayName("AgentController.getUserAgentsPage 与 AgentServiceImpl.getUserAgentsPage 分页加载并返回主人称呼")
    void getUserAgentsPageSupportsPaginationAndOwnerTitle() {
        AgentService agentServiceMock = mock(AgentService.class);
        AgentController controller = new AgentController(
                agentServiceMock,
                mock(AgentChatHistoryService.class),
                mock(AgentChatAudioService.class),
                mock(AgentChatSummaryService.class),
                mock(RedisUtils.class),
                mock(AgentTagService.class));
        when(agentServiceMock.getUserAgentsPage(any(), any(), any(), any(), any()))
                .thenReturn(new xiaozhi.common.page.PageData<>(List.of(), 0));

        try (MockedStatic<SecurityUser> sec = mockStatic(SecurityUser.class)) {
            sec.when(SecurityUser::getUser).thenReturn(superAdminDetail(1L));
            controller.getUserAgentsPage(2, 12, "老板", "name", null);
            verify(agentServiceMock).getUserAgentsPage(null, "老板", "name", 2, 12);

            sec.when(SecurityUser::getUser).thenReturn(normalUserDetail(100L));
            controller.getUserAgentsPage(1, 24, null, "name", 200L);
            verify(agentServiceMock).getUserAgentsPage(100L, null, "name", 1, 24);
        }

        // Service 层验证分页查询与 ownerTitle 返回
        AgentDao agentDao = mock(AgentDao.class);
        AgentTagDao agentTagDao = mock(AgentTagDao.class);
        TimbreService timbreService = mock(TimbreService.class);
        ModelConfigService modelConfigService = mock(ModelConfigService.class);
        RedisUtils redisUtils = mock(RedisUtils.class);
        DeviceService deviceService = mock(DeviceService.class);
        SysUserDao sysUserDao = mock(SysUserDao.class);

        AgentEntity entity = new AgentEntity();
        entity.setId("agent-p1");
        entity.setAgentName("小智");
        entity.setOwnerTitle("周总");
        entity.setUserId(200L);

        com.baomidou.mybatisplus.extension.plugins.pagination.Page<AgentEntity> mpPage =
                new com.baomidou.mybatisplus.extension.plugins.pagination.Page<>(2, 12);
        mpPage.setTotal(25);
        mpPage.setRecords(List.of(entity));
        when(agentDao.selectPage(any(com.baomidou.mybatisplus.extension.plugins.pagination.Page.class),
                any(QueryWrapper.class))).thenReturn(mpPage);
        when(deviceService.listByAgentId("agent-p1")).thenReturn(List.of());
        when(agentTagDao.selectByAgentId("agent-p1")).thenReturn(List.of());
        when(redisUtils.get(any())).thenReturn(0);

        AgentServiceImpl service = new AgentServiceImpl(
                agentDao, agentTagDao, timbreService, modelConfigService, redisUtils,
                deviceService, mock(AgentPluginMappingService.class), mock(AgentChatHistoryService.class),
                mock(AgentTemplateService.class), mock(ModelProviderService.class),
                mock(AgentContextProviderService.class), mock(AgentTagService.class),
                mock(CorrectWordFileService.class), mock(AgentSnapshotService.class), sysUserDao);

        xiaozhi.common.page.PageData<AgentDTO> pageData = service.getUserAgentsPage(null, null, "name", 2, 12);
        assertEquals(25, pageData.getTotal());
        assertEquals(1, pageData.getList().size());
        assertEquals("周总", pageData.getList().get(0).getOwnerTitle());
    }

    @Test
    @DisplayName("超管可清理未绑定设备的智能体，已绑定设备或普通用户不会被删除")
    void superAdminDeletesAgentsWithoutDevicesAndSkipsBoundAgents() {
        AgentDao agentDao = mock(AgentDao.class);
        DeviceService deviceService = mock(DeviceService.class);
        AgentChatHistoryService chatHistoryService = mock(AgentChatHistoryService.class);
        AgentPluginMappingService pluginMappingService = mock(AgentPluginMappingService.class);
        AgentContextProviderService contextProviderService = mock(AgentContextProviderService.class);
        AgentTagService agentTagService = mock(AgentTagService.class);
        CorrectWordFileService correctWordFileService = mock(CorrectWordFileService.class);
        AgentSnapshotService agentSnapshotService = mock(AgentSnapshotService.class);

        AgentServiceImpl service = new AgentServiceImpl(
                agentDao, mock(AgentTagDao.class), mock(TimbreService.class), mock(ModelConfigService.class),
                mock(RedisUtils.class), deviceService, pluginMappingService, chatHistoryService,
                mock(AgentTemplateService.class), mock(ModelProviderService.class),
                contextProviderService, agentTagService, correctWordFileService, agentSnapshotService,
                mock(SysUserDao.class));
        ReflectionTestUtils.setField(service, "baseDao", agentDao);

        when(agentDao.selectAgentIdsWithoutDevices(null)).thenReturn(List.of("empty-agent", "bound-later", " "));
        when(agentDao.selectByIdForUpdate("empty-agent")).thenReturn(new AgentEntity());
        when(agentDao.selectByIdForUpdate("bound-later")).thenReturn(new AgentEntity());
        when(agentDao.getDeviceCountByAgentId("empty-agent")).thenReturn(0);
        when(agentDao.getDeviceCountByAgentId("bound-later")).thenReturn(2);
        when(agentDao.deleteById(anyString())).thenReturn(1);

        try (MockedStatic<SecurityUser> sec = mockStatic(SecurityUser.class)) {
            sec.when(SecurityUser::getUser).thenReturn(normalUserDetail(100L));
            RenException denied = assertThrows(RenException.class, () -> service.deleteAgentsWithoutDevices(null));
            assertEquals(ErrorCode.NO_PERMISSION, denied.getCode());
            verify(agentDao, never()).selectAgentIdsWithoutDevices(any());

            sec.when(SecurityUser::getUser).thenReturn(superAdminDetail(1L));
            assertEquals(1, service.deleteAgentsWithoutDevices(null));
            when(agentDao.selectAgentIdsWithoutDevices(200L)).thenReturn(List.of());
            assertEquals(0, service.deleteAgentsWithoutDevices(200L));
        }

        verify(deviceService).deleteByAgentId("empty-agent");
        verify(deviceService, never()).deleteByAgentId("bound-later");
        verify(chatHistoryService).deleteByAgentId("empty-agent", true, true);
        verify(pluginMappingService).deleteByAgentId("empty-agent");
        verify(contextProviderService).deleteByAgentId("empty-agent");
        verify(correctWordFileService).deleteMappingsByAgentId("empty-agent");
        verify(agentTagService).deleteAgentTags("empty-agent");
        verify(agentSnapshotService).deleteByAgentId("empty-agent");
        verify(agentDao).deleteById("empty-agent");
        verify(agentDao, never()).deleteById("bound-later");
        verify(agentDao).selectAgentIdsWithoutDevices(200L);
    }

    @Test
    @DisplayName("AgentController.cleanupAgentsWithoutDevices 返回删除数量")
    void agentControllerReturnsCleanupCount() {
        AgentService agentService = mock(AgentService.class);
        AgentController controller = new AgentController(
                agentService,
                mock(AgentChatHistoryService.class),
                mock(AgentChatAudioService.class),
                mock(AgentChatSummaryService.class),
                mock(RedisUtils.class),
                mock(AgentTagService.class));
        when(agentService.deleteAgentsWithoutDevices(200L)).thenReturn(4);

        xiaozhi.common.utils.Result<Integer> result = controller.cleanupAgentsWithoutDevices(200L);

        assertEquals(0, result.getCode());
        assertEquals(4, result.getData());
        verify(agentService).deleteAgentsWithoutDevices(200L);
    }

    private UserDetail superAdminDetail(Long id) {
        UserDetail detail = new UserDetail();
        detail.setId(id);
        detail.setSuperAdmin(SuperAdminEnum.YES.value());
        detail.setRoleType(UserRoleTypeEnum.SUPER_ADMIN.value());
        return detail;
    }

    private UserDetail normalUserDetail(Long id) {
        UserDetail detail = new UserDetail();
        detail.setId(id);
        detail.setSuperAdmin(SuperAdminEnum.NO.value());
        detail.setRoleType(UserRoleTypeEnum.USER.value());
        return detail;
    }
}
