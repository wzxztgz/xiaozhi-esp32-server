package xiaozhi.modules.device.service;

import java.util.LinkedHashSet;
import java.util.List;
import java.util.Objects;
import java.util.Set;
import java.util.stream.Collectors;

import org.apache.commons.lang3.StringUtils;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.support.TransactionTemplate;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;

import lombok.extern.slf4j.Slf4j;
import xiaozhi.modules.agent.dao.AgentDao;
import xiaozhi.modules.agent.dao.AgentSnapshotDao;
import xiaozhi.modules.agent.dao.AgentVoicePrintDao;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.entity.AgentSnapshotEntity;
import xiaozhi.modules.agent.entity.AgentVoicePrintEntity;
import xiaozhi.modules.device.dao.DeviceDao;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.enums.UserRoleTypeEnum;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.service.SysUserService;
import xiaozhi.modules.sys.service.impl.SysUserServiceImpl;

/**
 * 历史语音绑定数据迁移服务（幂等）：
 * 将超级管理员名下已绑定手机号设备的历史智能体及其关联设备、快照、声纹迁移至对应手机号账号。
 * 同一手机号对应的多个历史智能体统一归入同一个 sys_user 账号。
 */
@Slf4j
@Service
public class VoiceBindAccountMigrationService {

    private final SysUserDao sysUserDao;
    private final SysUserService sysUserService;
    private final AgentDao agentDao;
    private final DeviceDao deviceDao;
    private final AgentSnapshotDao agentSnapshotDao;
    private final AgentVoicePrintDao agentVoicePrintDao;
    private final PlatformTransactionManager transactionManager;

    @Autowired
    public VoiceBindAccountMigrationService(
            SysUserDao sysUserDao,
            SysUserService sysUserService,
            AgentDao agentDao,
            DeviceDao deviceDao,
            AgentSnapshotDao agentSnapshotDao,
            AgentVoicePrintDao agentVoicePrintDao,
            @Autowired(required = false) PlatformTransactionManager transactionManager) {
        this.sysUserDao = sysUserDao;
        this.sysUserService = sysUserService;
        this.agentDao = agentDao;
        this.deviceDao = deviceDao;
        this.agentSnapshotDao = agentSnapshotDao;
        this.agentVoicePrintDao = agentVoicePrintDao;
        this.transactionManager = transactionManager;
    }

    public MigrationResult migrateHistoricalVoiceBindAgents() {
        List<SysUserEntity> superAdmins = findSuperAdmins();
        if (superAdmins == null || superAdmins.isEmpty()) {
            return new MigrationResult(0, 0, 0, 0);
        }

        Set<Long> superAdminIds = superAdmins.stream()
                .map(SysUserEntity::getId)
                .filter(Objects::nonNull)
                .collect(Collectors.toCollection(LinkedHashSet::new));
        if (superAdminIds.isEmpty()) {
            return new MigrationResult(0, 0, 0, 0);
        }

        QueryWrapper<AgentEntity> agentQuery = new QueryWrapper<>();
        agentQuery.in("user_id", superAdminIds);
        agentQuery.orderByAsc("created_at", "id");
        List<AgentEntity> superAdminAgents = agentDao.selectList(agentQuery);
        if (superAdminAgents == null || superAdminAgents.isEmpty()) {
            return new MigrationResult(0, 0, 0, 0);
        }

        Set<Long> targetUserIds = new LinkedHashSet<>();
        int migratedAgents = 0;
        int migratedDevices = 0;
        int skippedAgents = 0;

        for (AgentEntity agent : superAdminAgents) {
            if (agent == null || StringUtils.isBlank(agent.getId()) || agent.getUserId() == null) {
                skippedAgents++;
                continue;
            }
            List<DeviceEntity> devices = findDevicesByAgent(agent.getId());
            String phone = extractFirstValidPhone(devices);
            if (phone == null) {
                skippedAgents++;
                continue;
            }

            SysUserEntity targetUser = sysUserService.findOrCreateVoiceBindUser(phone, false);
            if (targetUser == null || targetUser.getId() == null) {
                skippedAgents++;
                continue;
            }
            // 若该手机号恰好属于当前超管本人，则保留归属不迁出
            if (targetUser.getId().equals(agent.getUserId())) {
                skippedAgents++;
                continue;
            }

            int updatedDeviceCount = migrateSingleAgent(agent, targetUser.getId(), superAdminIds);
            if (updatedDeviceCount >= 0) {
                targetUserIds.add(targetUser.getId());
                migratedAgents++;
                migratedDevices += updatedDeviceCount;
            } else {
                skippedAgents++;
            }
        }

        MigrationResult result = new MigrationResult(
                targetUserIds.size(), migratedAgents, migratedDevices, skippedAgents);
        if (migratedAgents > 0) {
            log.info("历史语音绑定数据迁移完成: targetAccounts={}, migratedAgents={}, migratedDevices={}, skippedAgents={}",
                    result.targetAccountCount(), result.migratedAgentCount(),
                    result.migratedDeviceCount(), result.skippedAgentCount());
        } else {
            log.info("历史语音绑定数据迁移检查完成: 无需迁移记录 (skippedAgents={})", result.skippedAgentCount());
        }
        return result;
    }

    private List<SysUserEntity> findSuperAdmins() {
        QueryWrapper<SysUserEntity> wrapper = new QueryWrapper<>();
        wrapper.eq("super_admin", SuperAdminEnum.YES.value())
                .or()
                .eq("role_type", UserRoleTypeEnum.SUPER_ADMIN.value());
        wrapper.orderByAsc("id");
        return sysUserDao.selectList(wrapper);
    }

    private List<DeviceEntity> findDevicesByAgent(String agentId) {
        QueryWrapper<DeviceEntity> wrapper = new QueryWrapper<>();
        wrapper.eq("agent_id", agentId);
        wrapper.orderByAsc("create_date", "id");
        return deviceDao.selectList(wrapper);
    }

    private String extractFirstValidPhone(List<DeviceEntity> devices) {
        if (devices == null || devices.isEmpty()) {
            return null;
        }
        for (DeviceEntity device : devices) {
            if (device == null || StringUtils.isBlank(device.getPhone())) {
                continue;
            }
            if (SysUserServiceImpl.normalizeToIntlMobile(device.getPhone()) != null) {
                return device.getPhone().trim();
            }
        }
        return null;
    }

    /**
     * 在独立事务中迁移单个智能体及其关联的设备、配置快照与声纹记录。
     * 返回更新的设备数量；若智能体归属已发生变化则返回 -1。
     */
    private int migrateSingleAgent(AgentEntity agent, Long targetUserId, Set<Long> superAdminIds) {
        if (transactionManager == null) {
            return doMigrateSingleAgent(agent, targetUserId, superAdminIds);
        }
        TransactionTemplate template = new TransactionTemplate(transactionManager);
        template.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRED);
        Integer count = template.execute(status -> doMigrateSingleAgent(agent, targetUserId, superAdminIds));
        return count != null ? count : -1;
    }

    private int doMigrateSingleAgent(AgentEntity agent, Long targetUserId, Set<Long> superAdminIds) {
        UpdateWrapper<AgentEntity> agentUpdate = new UpdateWrapper<>();
        agentUpdate.eq("id", agent.getId())
                .eq("user_id", agent.getUserId())
                .set("user_id", targetUserId);
        int agentRows = agentDao.update(null, agentUpdate);
        if (agentRows <= 0) {
            return -1;
        }

        // 保留 ai_device.phone 不变，兼容技能绑定与短信等既有链路
        UpdateWrapper<DeviceEntity> deviceUpdate = new UpdateWrapper<>();
        deviceUpdate.eq("agent_id", agent.getId())
                .set("user_id", targetUserId);
        int deviceRows = deviceDao.update(null, deviceUpdate);

        UpdateWrapper<AgentSnapshotEntity> snapshotUpdate = new UpdateWrapper<>();
        snapshotUpdate.eq("agent_id", agent.getId())
                .set("user_id", targetUserId);
        agentSnapshotDao.update(null, snapshotUpdate);

        UpdateWrapper<AgentVoicePrintEntity> voicePrintUpdate = new UpdateWrapper<>();
        voicePrintUpdate.eq("agent_id", agent.getId())
                .in("creator", superAdminIds)
                .set("creator", targetUserId);
        agentVoicePrintDao.update(null, voicePrintUpdate);

        return Math.max(deviceRows, 0);
    }

    public record MigrationResult(
            int targetAccountCount,
            int migratedAgentCount,
            int migratedDeviceCount,
            int skippedAgentCount) {
    }
}
