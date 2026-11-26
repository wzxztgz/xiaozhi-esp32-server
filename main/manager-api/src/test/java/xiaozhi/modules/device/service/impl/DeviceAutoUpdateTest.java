package xiaozhi.modules.device.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.ArgumentMatchers.startsWith;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.springframework.aop.framework.ProxyFactory;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;

import xiaozhi.common.constant.Constant;
import xiaozhi.common.redis.RedisUtils;
import xiaozhi.modules.device.controller.OTAMagController;
import xiaozhi.modules.device.dao.DeviceDao;
import xiaozhi.modules.device.dao.OtaReleaseDao;
import xiaozhi.modules.device.dao.OtaReleaseTargetDao;
import xiaozhi.modules.device.dto.DeviceReportReqDTO;
import xiaozhi.modules.device.dto.DeviceReportRespDTO;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.device.entity.OtaReleaseEntity;
import xiaozhi.modules.device.service.OtaReleaseNotifier;
import xiaozhi.modules.device.service.OtaReleaseService;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.service.SysParamsService;

@DisplayName("设备自动升级与多账号发布投放回归测试")
class DeviceAutoUpdateTest {

    private static final String MAC_ADDRESS = "00:11:22:33:44:55";
    private static final String BOARD_TYPE = "test-board";
    private static final String CURRENT_VERSION = "1.0.0";
    private static final long ALLOWED_USER_ID = 1001L;
    private static final long OUTSIDE_USER_ID = 2002L;

    @Test
    @DisplayName("#3299 自动升级关闭时 OTA 响应不包含固件")
    void disabledAutoUpdateOmitsFirmware() {
        OtaReleaseService releaseService = mock(OtaReleaseService.class);
        DeviceServiceImpl service = proxiedService(deviceWithAutoUpdate(0, ALLOWED_USER_ID), releaseService,
                mock(RedisUtils.class));

        DeviceReportRespDTO response = service.checkDeviceActive(
                MAC_ADDRESS, MAC_ADDRESS, deviceReport(CURRENT_VERSION));

        assertNull(response.getFirmware());
        verifyNoInteractions(releaseService);
    }

    @Test
    @DisplayName("自动升级开启且无投放发布时返回当前版本和无效地址")
    void enabledAutoUpdateChecksActiveRelease() {
        OtaReleaseService releaseService = mock(OtaReleaseService.class);
        when(releaseService.findActiveReleaseForDevice(BOARD_TYPE, ALLOWED_USER_ID)).thenReturn(null);
        DeviceServiceImpl service = proxiedService(deviceWithAutoUpdate(1, ALLOWED_USER_ID), releaseService,
                mock(RedisUtils.class));

        DeviceReportRespDTO response = service.checkDeviceActive(
                MAC_ADDRESS, MAC_ADDRESS, deviceReport(CURRENT_VERSION));

        assertNotNull(response.getFirmware());
        assertEquals(CURRENT_VERSION, response.getFirmware().getVersion());
        assertEquals(Constant.INVALID_FIRMWARE_URL, response.getFirmware().getUrl());
        verify(releaseService).findActiveReleaseForDevice(BOARD_TYPE, ALLOWED_USER_ID);
    }

    @Test
    @DisplayName("受众外账号不下发固件")
    void userOutsideAudienceDoesNotReceiveFirmware() {
        OtaReleaseDao releaseDao = mock(OtaReleaseDao.class);
        OtaReleaseTargetDao targetDao = mock(OtaReleaseTargetDao.class);
        OtaReleaseEntity published = release("rel-1", "1.2.0", OtaReleaseEntity.STATUS_PUBLISHED,
                OtaReleaseEntity.AUDIENCE_USERS);
        when(releaseDao.selectOne(any(QueryWrapper.class))).thenReturn(published);
        when(targetDao.selectCount(any(QueryWrapper.class))).thenReturn(0L);

        OtaReleaseServiceImpl releaseService = new OtaReleaseServiceImpl(
                releaseDao, targetDao, mock(DeviceDao.class), mock(SysUserDao.class),
                mock(SysParamsService.class), null, null, mock(OtaReleaseNotifier.class));
        RedisUtils redisUtils = mock(RedisUtils.class);
        DeviceServiceImpl service = proxiedService(deviceWithAutoUpdate(1, OUTSIDE_USER_ID), releaseService,
                redisUtils);

        DeviceReportRespDTO response = service.checkDeviceActive(
                MAC_ADDRESS, MAC_ADDRESS, deviceReport(CURRENT_VERSION));

        assertNotNull(response.getFirmware());
        assertEquals(CURRENT_VERSION, response.getFirmware().getVersion());
        assertEquals(Constant.INVALID_FIRMWARE_URL, response.getFirmware().getUrl());
        verify(redisUtils, never()).set(startsWith("ota:id:"), any());
    }

    @Test
    @DisplayName("暂停的发布不下发固件")
    void pausedReleaseDoesNotDeliverFirmware() {
        OtaReleaseDao releaseDao = mock(OtaReleaseDao.class);
        // findPublishedRelease 只查 status = published，暂停的发布查询不到
        when(releaseDao.selectOne(any(QueryWrapper.class))).thenReturn(null);

        OtaReleaseServiceImpl releaseService = new OtaReleaseServiceImpl(
                releaseDao, mock(OtaReleaseTargetDao.class), mock(DeviceDao.class), mock(SysUserDao.class),
                mock(SysParamsService.class), null, null, mock(OtaReleaseNotifier.class));
        RedisUtils redisUtils = mock(RedisUtils.class);
        DeviceServiceImpl service = proxiedService(deviceWithAutoUpdate(1, ALLOWED_USER_ID), releaseService,
                redisUtils);

        DeviceReportRespDTO response = service.checkDeviceActive(
                MAC_ADDRESS, MAC_ADDRESS, deviceReport(CURRENT_VERSION));

        assertEquals(CURRENT_VERSION, response.getFirmware().getVersion());
        assertEquals(Constant.INVALID_FIRMWARE_URL, response.getFirmware().getUrl());
        verify(redisUtils, never()).set(startsWith("ota:id:"), any());
    }

    @Test
    @DisplayName("版本更高且在受众内时下发新固件下载地址")
    void higherVersionInAudienceDeliversFirmwareUrl() {
        OtaReleaseService releaseService = mock(OtaReleaseService.class);
        OtaReleaseEntity published = release("rel-2", "1.2.0", OtaReleaseEntity.STATUS_PUBLISHED,
                OtaReleaseEntity.AUDIENCE_ALL);
        when(releaseService.findActiveReleaseForDevice(BOARD_TYPE, ALLOWED_USER_ID)).thenReturn(published);
        RedisUtils redisUtils = mock(RedisUtils.class);
        DeviceServiceImpl service = proxiedService(deviceWithAutoUpdate(1, ALLOWED_USER_ID), releaseService,
                redisUtils);

        DeviceReportRespDTO response = service.checkDeviceActive(
                MAC_ADDRESS, MAC_ADDRESS, deviceReport(CURRENT_VERSION));

        assertNotNull(response.getFirmware());
        assertEquals("1.2.0", response.getFirmware().getVersion());
        assertTrue(response.getFirmware().getUrl().startsWith("https://ota.example.com/xiaozhi/otaMag/download/"));
        verify(redisUtils).set(startsWith("ota:id:"), eq(OTAMagController.RELEASE_PREFIX + "rel-2"));
    }

    @Test
    @DisplayName("版本不高于当前版本或含非数字分段时不下发且不抛异常")
    void sameLowerOrNonNumericVersionDoesNotUpgrade() {
        OtaReleaseService releaseService = mock(OtaReleaseService.class);
        OtaReleaseEntity published = release("rel-3", "1.2.0", OtaReleaseEntity.STATUS_PUBLISHED,
                OtaReleaseEntity.AUDIENCE_ALL);
        when(releaseService.findActiveReleaseForDevice(BOARD_TYPE, ALLOWED_USER_ID)).thenReturn(published);
        RedisUtils redisUtils = mock(RedisUtils.class);
        DeviceServiceImpl service = proxiedService(deviceWithAutoUpdate(1, ALLOWED_USER_ID), releaseService,
                redisUtils);

        DeviceReportRespDTO sameResp = service.checkDeviceActive(
                MAC_ADDRESS, MAC_ADDRESS, deviceReport("1.2.0"));
        assertEquals("1.2.0", sameResp.getFirmware().getVersion());
        assertEquals(Constant.INVALID_FIRMWARE_URL, sameResp.getFirmware().getUrl());

        DeviceReportRespDTO higherDeviceResp = service.checkDeviceActive(
                MAC_ADDRESS, MAC_ADDRESS, deviceReport("2.0.0"));
        assertEquals("2.0.0", higherDeviceResp.getFirmware().getVersion());
        assertEquals(Constant.INVALID_FIRMWARE_URL, higherDeviceResp.getFirmware().getUrl());

        DeviceReportRespDTO nonNumericResp = service.checkDeviceActive(
                MAC_ADDRESS, MAC_ADDRESS, deviceReport("1.0.0-beta1"));
        assertEquals("1.0.0-beta1", nonNumericResp.getFirmware().getVersion());
        assertEquals(Constant.INVALID_FIRMWARE_URL, nonNumericResp.getFirmware().getUrl());

        verify(redisUtils, never()).set(startsWith("ota:id:"), any());
    }

    private DeviceServiceImpl proxiedService(DeviceEntity device, OtaReleaseService releaseService,
            RedisUtils redisUtils) {
        SysParamsService sysParamsService = mock(SysParamsService.class);
        when(sysParamsService.getValue(Constant.SERVER_WEBSOCKET, true))
                .thenReturn("ws://127.0.0.1:8000/xiaozhi/v1/");
        when(sysParamsService.getValue(Constant.SERVER_AUTH_ENABLED, true)).thenReturn("false");
        when(sysParamsService.getValue(Constant.SERVER_MQTT_GATEWAY, true)).thenReturn(null);
        when(sysParamsService.getValue(Constant.SERVER_OTA, true))
                .thenReturn("https://ota.example.com/xiaozhi/ota/");

        DeviceServiceImpl target = new DeviceServiceImpl(
                null, null, sysParamsService, redisUtils, releaseService, null, null) {
            @Override
            public DeviceEntity getDeviceByMacAddress(String macAddress) {
                return device;
            }

            @Override
            public void updateDeviceConnectionInfo(String agentId, String deviceId, String appVersion) {
                // No-op: connection timestamps are outside this OTA decision test.
            }
        };

        ProxyFactory proxyFactory = new ProxyFactory(target);
        proxyFactory.setProxyTargetClass(true);
        proxyFactory.setExposeProxy(true);
        return (DeviceServiceImpl) proxyFactory.getProxy();
    }

    private DeviceEntity deviceWithAutoUpdate(int autoUpdate, long userId) {
        DeviceEntity device = new DeviceEntity();
        device.setId("device-id");
        device.setAgentId("agent-id");
        device.setUserId(userId);
        device.setMacAddress(MAC_ADDRESS);
        device.setBoard(BOARD_TYPE);
        device.setAutoUpdate(autoUpdate);
        return device;
    }

    private OtaReleaseEntity release(String id, String version, String status, String audienceType) {
        OtaReleaseEntity entity = new OtaReleaseEntity();
        entity.setId(id);
        entity.setType(BOARD_TYPE);
        entity.setVersion(version);
        entity.setStatus(status);
        entity.setAudienceType(audienceType);
        return entity;
    }

    private DeviceReportReqDTO deviceReport(String version) {
        DeviceReportReqDTO report = new DeviceReportReqDTO();
        DeviceReportReqDTO.Application application = new DeviceReportReqDTO.Application();
        application.setVersion(version);
        report.setApplication(application);
        DeviceReportReqDTO.BoardInfo board = new DeviceReportReqDTO.BoardInfo();
        board.setType(BOARD_TYPE);
        report.setBoard(board);
        return report;
    }
}
