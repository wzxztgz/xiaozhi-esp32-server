package xiaozhi.modules.device.service;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.isNull;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.List;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;

import xiaozhi.modules.agent.dao.AgentDao;
import xiaozhi.modules.agent.dao.AgentSnapshotDao;
import xiaozhi.modules.agent.dao.AgentVoicePrintDao;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.device.dao.DeviceDao;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.enums.UserRoleTypeEnum;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.service.SysUserService;

@DisplayName("历史语音绑定数据幂等迁移测试")
class VoiceBindAccountMigrationServiceTest {

    @Test
    @DisplayName("同手机号多个历史智能体聚合迁移到同一账号；无手机号及超管自有手机号智能体保留；重复执行幂等")
    void migratesHistoricalAgentsByPhoneIdempotently() {
        SysUserDao sysUserDao = mock(SysUserDao.class);
        SysUserService sysUserService = mock(SysUserService.class);
        AgentDao agentDao = mock(AgentDao.class);
        DeviceDao deviceDao = mock(DeviceDao.class);
        AgentSnapshotDao snapshotDao = mock(AgentSnapshotDao.class);
        AgentVoicePrintDao voicePrintDao = mock(AgentVoicePrintDao.class);

        SysUserEntity superAdmin = new SysUserEntity();
        superAdmin.setId(1L);
        superAdmin.setUsername("admin");
        superAdmin.setMobile("+8613999999999");
        superAdmin.setSuperAdmin(SuperAdminEnum.YES.value());
        superAdmin.setRoleType(UserRoleTypeEnum.SUPER_ADMIN.value());
        when(sysUserDao.selectList(any(QueryWrapper.class))).thenReturn(List.of(superAdmin));

        AgentEntity a1 = agent("agent-1", 1L);
        AgentEntity a2 = agent("agent-2", 1L);
        AgentEntity aNoPhone = agent("agent-no-phone", 1L);
        AgentEntity aAdminPhone = agent("agent-admin-phone", 1L);

        // 第一次执行返回 4 个超管智能体；第二次执行时仅剩未迁移的 2 个
        when(agentDao.selectList(any(QueryWrapper.class)))
                .thenReturn(List.of(a1, a2, aNoPhone, aAdminPhone))
                .thenReturn(List.of(aNoPhone, aAdminPhone));

        when(deviceDao.selectList(any(QueryWrapper.class)))
                .thenReturn(List.of(device("dev-1", "agent-1", "13800138000")))
                .thenReturn(List.of(device("dev-2", "agent-2", "+8613800138000")))
                .thenReturn(List.of(device("dev-3", "agent-no-phone", null)))
                .thenReturn(List.of(device("dev-4", "agent-admin-phone", "13999999999")))
                // 第二次执行时仅查保留的 2 个
                .thenReturn(List.of(device("dev-3", "agent-no-phone", null)))
                .thenReturn(List.of(device("dev-4", "agent-admin-phone", "13999999999")));

        SysUserEntity phoneUser = new SysUserEntity();
        phoneUser.setId(9001L);
        phoneUser.setUsername("13800138000");
        phoneUser.setMobile("+8613800138000");

        when(sysUserService.findOrCreateVoiceBindUser("13800138000", false)).thenReturn(phoneUser);
        when(sysUserService.findOrCreateVoiceBindUser("+8613800138000", false)).thenReturn(phoneUser);
        when(sysUserService.findOrCreateVoiceBindUser("13999999999", false)).thenReturn(superAdmin);

        when(agentDao.update(isNull(), any(UpdateWrapper.class))).thenReturn(1);
        when(deviceDao.update(isNull(), any(UpdateWrapper.class))).thenReturn(1);
        when(snapshotDao.update(isNull(), any(UpdateWrapper.class))).thenReturn(1);
        when(voicePrintDao.update(isNull(), any(UpdateWrapper.class))).thenReturn(1);

        VoiceBindAccountMigrationService migrationService = new VoiceBindAccountMigrationService(
                sysUserDao, sysUserService, agentDao, deviceDao, snapshotDao, voicePrintDao, null);

        // 首次迁移：2 个同手机号智能体归入同一个目标账号，2 个跳过
        VoiceBindAccountMigrationService.MigrationResult first = migrationService.migrateHistoricalVoiceBindAgents();
        assertEquals(1, first.targetAccountCount());
        assertEquals(2, first.migratedAgentCount());
        assertEquals(2, first.migratedDeviceCount());
        assertEquals(2, first.skippedAgentCount());

        verify(agentDao, times(2)).update(isNull(), any(UpdateWrapper.class));
        verify(deviceDao, times(2)).update(isNull(), any(UpdateWrapper.class));
        verify(snapshotDao, times(2)).update(isNull(), any(UpdateWrapper.class));
        verify(voicePrintDao, times(2)).update(isNull(), any(UpdateWrapper.class));

        // 二次重跑完全幂等：0 迁移
        VoiceBindAccountMigrationService.MigrationResult second = migrationService.migrateHistoricalVoiceBindAgents();
        assertEquals(0, second.targetAccountCount());
        assertEquals(0, second.migratedAgentCount());
        assertEquals(0, second.migratedDeviceCount());
        assertEquals(2, second.skippedAgentCount());

        // 总更新次数仍为 2，未重复更新
        verify(agentDao, times(2)).update(isNull(), any(UpdateWrapper.class));
    }

    @Test
    @DisplayName("没有超管账号时安全返回空结果")
    void returnsZeroWhenNoSuperAdminExists() {
        SysUserDao sysUserDao = mock(SysUserDao.class);
        when(sysUserDao.selectList(any(QueryWrapper.class))).thenReturn(List.of());
        AgentDao agentDao = mock(AgentDao.class);

        VoiceBindAccountMigrationService service = new VoiceBindAccountMigrationService(
                sysUserDao, mock(SysUserService.class), agentDao, mock(DeviceDao.class),
                mock(AgentSnapshotDao.class), mock(AgentVoicePrintDao.class), null);

        VoiceBindAccountMigrationService.MigrationResult res = service.migrateHistoricalVoiceBindAgents();
        assertEquals(0, res.migratedAgentCount());
        verify(agentDao, never()).selectList(any());
    }

    private AgentEntity agent(String id, Long userId) {
        AgentEntity e = new AgentEntity();
        e.setId(id);
        e.setUserId(userId);
        return e;
    }

    private DeviceEntity device(String id, String agentId, String phone) {
        DeviceEntity d = new DeviceEntity();
        d.setId(id);
        d.setAgentId(agentId);
        d.setPhone(phone);
        return d;
    }
}
