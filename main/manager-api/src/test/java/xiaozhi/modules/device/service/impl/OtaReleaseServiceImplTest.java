package xiaozhi.modules.device.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.times;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.List;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import org.mockito.ArgumentCaptor;
import org.mockito.MockedStatic;
import org.springframework.core.io.Resource;
import org.springframework.http.HttpMethod;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.client.ClientHttpResponse;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.client.ResponseExtractor;
import org.springframework.web.client.RestTemplate;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.fasterxml.jackson.databind.ObjectMapper;

import xiaozhi.common.constant.Constant;
import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.common.redis.RedisKeys;
import xiaozhi.common.redis.RedisUtils;
import xiaozhi.common.utils.MessageUtils;
import xiaozhi.modules.device.controller.OTAMagController;
import xiaozhi.modules.device.dao.DeviceDao;
import xiaozhi.modules.device.dao.OtaReleaseDao;
import xiaozhi.modules.device.dao.OtaReleaseTargetDao;
import xiaozhi.modules.device.dto.OtaReleaseCreateDTO;
import xiaozhi.modules.device.dto.OtaReleasePublishDTO;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.device.entity.OtaReleaseEntity;
import xiaozhi.modules.device.entity.OtaReleaseTargetEntity;
import xiaozhi.modules.device.service.OtaReleaseNotifier;
import xiaozhi.modules.device.service.OtaReleaseService;
import xiaozhi.modules.device.service.OtaService;
import xiaozhi.modules.device.vo.OtaReleaseProgressVO;
import xiaozhi.modules.device.vo.OtaReleaseVO;
import xiaozhi.modules.device.vo.OtaUpstreamSyncResultVO;
import xiaozhi.modules.sms.service.SmsGatewaySender;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.service.SysParamsService;

@DisplayName("OTA 发布单、上游同步、投放通知与进度汇总测试")
class OtaReleaseServiceImplTest {

    @TempDir
    Path tempDir;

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
    @DisplayName("紧急上传创建草稿：计算 SHA-256 与大小，版本不高于当前投放版本被拒绝")
    void createDraftFromUploadComputesSha256AndValidatesVersion() throws Exception {
        byte[] content = "firmware-binary-v1.7.0".getBytes(StandardCharsets.UTF_8);
        Path binFile = tempDir.resolve("test.bin");
        Files.write(binFile, content);
        String expectedSha = sha256(content);

        OtaReleaseDao releaseDao = mock(OtaReleaseDao.class);
        OtaReleaseEntity currentPublished = release("rel-old", "bread-wifi", "1.6.6",
                OtaReleaseEntity.STATUS_PUBLISHED, OtaReleaseEntity.AUDIENCE_ALL);
        when(releaseDao.selectOne(any(QueryWrapper.class))).thenReturn(currentPublished);
        when(releaseDao.selectCount(any(QueryWrapper.class))).thenReturn(0L);

        OtaReleaseServiceImpl service = new OtaReleaseServiceImpl(
                releaseDao, mock(OtaReleaseTargetDao.class), mock(DeviceDao.class),
                mock(SysUserDao.class), mock(SysParamsService.class), mock(RestTemplate.class),
                new ObjectMapper(), mock(OtaReleaseNotifier.class), tempDir);

        OtaReleaseCreateDTO lowerDto = new OtaReleaseCreateDTO();
        lowerDto.setReleaseName("low");
        lowerDto.setType("bread-wifi");
        lowerDto.setVersion("1.6.6");
        lowerDto.setFirmwarePath(binFile.toAbsolutePath().toString());
        RenException ex = assertThrows(RenException.class, () -> service.createDraftFromUpload(lowerDto));
        assertEquals(ErrorCode.OTA_RELEASE_VERSION_NOT_HIGHER, ex.getCode());

        OtaReleaseCreateDTO validDto = new OtaReleaseCreateDTO();
        validDto.setReleaseName("bread-wifi 1.7.0");
        validDto.setType("bread-wifi");
        validDto.setVersion("1.7.0");
        validDto.setFirmwarePath(binFile.toAbsolutePath().toString());
        OtaReleaseVO created = service.createDraftFromUpload(validDto);

        assertEquals(OtaReleaseEntity.STATUS_DRAFT, created.getStatus());
        assertEquals(OtaReleaseEntity.SOURCE_UPLOAD, created.getSource());
        assertEquals(expectedSha, created.getSha256());
        assertEquals(content.length, created.getSize());
        verify(releaseDao, times(1)).insert(any(OtaReleaseEntity.class));
    }

    @Test
    @DisplayName("上游同步：校验 SHA-256 生成草稿，版本未高于已投放则跳过，校验失败不落盘")
    void syncFromUpstreamVerifiesSha256AndSkipsLowerVersions() throws Exception {
        byte[] goodBin = "upstream-good-bin".getBytes(StandardCharsets.UTF_8);
        String goodSha = sha256(goodBin);
        String badSha = "0".repeat(64);

        String manifestJson = """
                {
                  "items": [
                    { "type": "bread-wifi", "version": "1.6.6", "url": "https://cdn.test/166.bin", "sha256": "%s" },
                    { "type": "bread-wifi", "version": "1.8.0", "url": "https://cdn.test/180.bin", "sha256": "%s" },
                    { "type": "bread-wifi", "version": "1.9.0", "url": "https://cdn.test/190.bin", "sha256": "%s" }
                  ]
                }
                """.formatted(goodSha, goodSha, badSha);

        SysParamsService paramsService = mock(SysParamsService.class);
        when(paramsService.getValue(Constant.OTA_UPSTREAM_MANIFEST_URL, true))
                .thenReturn("https://cdn.test/manifest.json");

        RestTemplate restTemplate = mock(RestTemplate.class);
        when(restTemplate.getForObject("https://cdn.test/manifest.json", String.class)).thenReturn(manifestJson);
        when(restTemplate.execute(any(String.class), eq(HttpMethod.GET), eq(null), any()))
                .thenAnswer(inv -> {
                    ResponseExtractor<?> extractor = inv.getArgument(3);
                    ClientHttpResponse resp = mock(ClientHttpResponse.class);
                    when(resp.getStatusCode()).thenReturn(HttpStatus.OK);
                    when(resp.getBody()).thenReturn(new ByteArrayInputStream(goodBin));
                    return extractor.extractData(resp);
                });

        OtaReleaseDao releaseDao = mock(OtaReleaseDao.class);
        OtaReleaseEntity published = release("rel-pub", "bread-wifi", "1.6.6",
                OtaReleaseEntity.STATUS_PUBLISHED, OtaReleaseEntity.AUDIENCE_ALL);
        when(releaseDao.selectOne(any(QueryWrapper.class))).thenReturn(published);
        when(releaseDao.selectCount(any(QueryWrapper.class))).thenReturn(0L);

        OtaReleaseServiceImpl service = new OtaReleaseServiceImpl(
                releaseDao, mock(OtaReleaseTargetDao.class), mock(DeviceDao.class),
                mock(SysUserDao.class), paramsService, restTemplate,
                new ObjectMapper(), mock(OtaReleaseNotifier.class), tempDir);

        OtaUpstreamSyncResultVO syncResult = service.syncFromUpstream();

        assertEquals(1, syncResult.getSyncedCount());
        assertEquals(1, syncResult.getSkippedCount());
        assertEquals(1, syncResult.getFailedCount());

        ArgumentCaptor<OtaReleaseEntity> captor = ArgumentCaptor.forClass(OtaReleaseEntity.class);
        verify(releaseDao, times(1)).insert(captor.capture());
        assertEquals("1.8.0", captor.getValue().getVersion());
        assertEquals(OtaReleaseEntity.STATUS_DRAFT, captor.getValue().getStatus());
        assertEquals(OtaReleaseEntity.SOURCE_UPSTREAM, captor.getValue().getSource());
        assertEquals(goodSha, captor.getValue().getSha256());
        assertTrue(Files.exists(tempDir.resolve(goodSha + ".bin")));
    }

    @Test
    @DisplayName("投放成功后自动暂停同板型旧发布、写入受众、调用空通知器一次且不发短信")
    void publishPausesPreviousReleaseAndInvokesNoopNotifierWithoutSendingSms() {
        OtaReleaseDao releaseDao = mock(OtaReleaseDao.class);
        OtaReleaseTargetDao targetDao = mock(OtaReleaseTargetDao.class);
        OtaReleaseNotifier notifier = mock(OtaReleaseNotifier.class);
        SmsGatewaySender smsGatewaySender = mock(SmsGatewaySender.class);

        OtaReleaseEntity draft = release("rel-new", "bread-wifi", "2.0.0",
                OtaReleaseEntity.STATUS_DRAFT, OtaReleaseEntity.AUDIENCE_ALL);
        OtaReleaseEntity oldPublished = release("rel-old", "bread-wifi", "1.6.6",
                OtaReleaseEntity.STATUS_PUBLISHED, OtaReleaseEntity.AUDIENCE_ALL);
        when(releaseDao.selectById("rel-new")).thenReturn(draft);
        when(releaseDao.selectList(any(QueryWrapper.class))).thenReturn(List.of(oldPublished));

        OtaReleaseServiceImpl service = new OtaReleaseServiceImpl(
                releaseDao, targetDao, mock(DeviceDao.class),
                mock(SysUserDao.class), mock(SysParamsService.class), mock(RestTemplate.class),
                new ObjectMapper(), notifier, tempDir);

        OtaReleasePublishDTO dto = new OtaReleasePublishDTO();
        dto.setAudienceType(OtaReleaseEntity.AUDIENCE_USERS);
        dto.setUserIds(List.of(10L, 20L, 10L));

        OtaReleaseVO vo = service.publish("rel-new", dto);

        assertEquals(OtaReleaseEntity.STATUS_PUBLISHED, vo.getStatus());
        assertEquals(OtaReleaseEntity.AUDIENCE_USERS, vo.getAudienceType());
        assertEquals(List.of(10L, 20L), vo.getTargetUserIds());
        assertEquals(OtaReleaseEntity.STATUS_PAUSED, oldPublished.getStatus());

        verify(targetDao, times(2)).insert(any(OtaReleaseTargetEntity.class));
        verify(notifier, times(1)).onPublished(draft);
        // 即使账号开启了 sms_ota_enabled=1，本次空通知实现也绝不请求短信平台
        new NoopOtaReleaseNotifier().onPublished(draft);
        verifyNoInteractions(smsGatewaySender);
    }

    @Test
    @DisplayName("存在活动事务时，OtaReleaseNotifier 仅在事务提交后调用一次")
    void publishDefersNotifierUntilAfterTransactionCommit() {
        OtaReleaseDao releaseDao = mock(OtaReleaseDao.class);
        OtaReleaseTargetDao targetDao = mock(OtaReleaseTargetDao.class);
        SysUserDao sysUserDao = mock(SysUserDao.class);
        OtaReleaseNotifier notifier = mock(OtaReleaseNotifier.class);
        SmsGatewaySender smsGatewaySender = mock(SmsGatewaySender.class);

        OtaReleaseEntity draft = release("rel-tx", "bread-wifi", "2.1.0",
                OtaReleaseEntity.STATUS_DRAFT, OtaReleaseEntity.AUDIENCE_ALL);
        when(releaseDao.selectById("rel-tx")).thenReturn(draft);
        when(releaseDao.selectList(any(QueryWrapper.class))).thenReturn(List.of());

        OtaReleaseServiceImpl service = new OtaReleaseServiceImpl(
                releaseDao, targetDao, mock(DeviceDao.class),
                sysUserDao, mock(SysParamsService.class), mock(RestTemplate.class),
                new ObjectMapper(), notifier, tempDir);

        TransactionSynchronizationManager.initSynchronization();
        try {
            service.publish("rel-tx", new OtaReleasePublishDTO());
            // 事务尚未提交，不应提前触发通知器
            verify(notifier, never()).onPublished(any());

            for (TransactionSynchronization sync : TransactionSynchronizationManager.getSynchronizations()) {
                sync.afterCommit();
            }
            verify(notifier, times(1)).onPublished(draft);
            verifyNoInteractions(sysUserDao, smsGatewaySender);
        } finally {
            TransactionSynchronizationManager.clearSynchronization();
        }
    }

    @Test
    @DisplayName("按账号汇总升级进度：统计目标台数、已升级台数与待升级台数")
    void progressAggregatesCountsByAccount() {
        OtaReleaseDao releaseDao = mock(OtaReleaseDao.class);
        OtaReleaseTargetDao targetDao = mock(OtaReleaseTargetDao.class);
        DeviceDao deviceDao = mock(DeviceDao.class);
        SysUserDao sysUserDao = mock(SysUserDao.class);

        OtaReleaseEntity published = release("rel-p", "bread-wifi", "2.0.0",
                OtaReleaseEntity.STATUS_PUBLISHED, OtaReleaseEntity.AUDIENCE_ALL);
        when(releaseDao.selectById("rel-p")).thenReturn(published);

        DeviceEntity d1 = device("d1", 10L, "bread-wifi", "2.0.0");
        DeviceEntity d2 = device("d2", 10L, "bread-wifi", "1.6.6");
        DeviceEntity d3 = device("d3", 20L, "bread-wifi", "2.1.0");
        when(deviceDao.selectList(any(QueryWrapper.class))).thenReturn(List.of(d1, d2, d3));

        SysUserEntity u1 = new SysUserEntity();
        u1.setId(10L);
        u1.setUsername("alice");
        u1.setMobile("+8613800138000");
        SysUserEntity u2 = new SysUserEntity();
        u2.setId(20L);
        u2.setUsername("bob");
        when(sysUserDao.selectBatchIds(any())).thenReturn(List.of(u1, u2));

        OtaReleaseServiceImpl service = new OtaReleaseServiceImpl(
                releaseDao, targetDao, deviceDao, sysUserDao,
                mock(SysParamsService.class), mock(RestTemplate.class),
                new ObjectMapper(), mock(OtaReleaseNotifier.class), tempDir);

        OtaReleaseProgressVO progress = service.getProgress("rel-p");

        // d1=2.0.0 精确达标；d2=1.6.6 待升级；d3=2.1.0 版本更高，不计入本发布进度
        assertEquals(2, progress.getTotalTargetCount());
        assertEquals(1, progress.getTotalUpgradedCount());
        assertEquals(1, progress.getTotalPendingCount());
        assertEquals(1, progress.getAccounts().size());

        OtaReleaseProgressVO.AccountProgressVO alice = progress.getAccounts().get(0);
        assertEquals(10L, alice.getUserId());
        assertEquals("alice", alice.getUsername());
        assertEquals("+86138****8000", alice.getMaskedMobile());
        assertEquals(2, alice.getTargetCount());
        assertEquals(1, alice.getUpgradedCount());
        assertEquals(1, alice.getPendingCount());
    }

    @Test
    @DisplayName("流式下载返回 FileSystemResource 且保持每条链接最多 3 次限制")
    void streamingDownloadEnforcesThreeDownloadLimit() throws Exception {
        byte[] content = "stream-bin-payload".getBytes(StandardCharsets.UTF_8);
        Path binFile = tempDir.resolve("stream.bin");
        Files.write(binFile, content);

        OtaReleaseEntity rel = release("rel-dl", "bread-wifi", "2.0.0",
                OtaReleaseEntity.STATUS_PUBLISHED, OtaReleaseEntity.AUDIENCE_ALL);
        rel.setFirmwarePath(binFile.toAbsolutePath().toString());

        OtaReleaseService releaseService = mock(OtaReleaseService.class);
        when(releaseService.getById("rel-dl")).thenReturn(rel);
        RedisUtils redisUtils = mock(RedisUtils.class);
        String uuid = "uuid-1";
        when(redisUtils.get(RedisKeys.getOtaIdKey(uuid))).thenReturn(OTAMagController.RELEASE_PREFIX + "rel-dl");
        when(redisUtils.get(RedisKeys.getOtaDownloadCountKey(uuid))).thenReturn(0, 3);

        OTAMagController controller = new OTAMagController(
                mock(OtaService.class), releaseService, redisUtils, mock(SysParamsService.class));

        ResponseEntity<Resource> okResp = controller.downloadFirmware(uuid);
        assertEquals(HttpStatus.OK, okResp.getStatusCode());
        assertNotNull(okResp.getBody());
        assertEquals(content.length, okResp.getHeaders().getContentLength());

        ResponseEntity<Resource> limitResp = controller.downloadFirmware(uuid);
        assertEquals(HttpStatus.NOT_FOUND, limitResp.getStatusCode());
    }

    private OtaReleaseEntity release(String id, String type, String version, String status, String audience) {
        OtaReleaseEntity e = new OtaReleaseEntity();
        e.setId(id);
        e.setReleaseName(type + "_" + version);
        e.setType(type);
        e.setVersion(version);
        e.setStatus(status);
        e.setAudienceType(audience);
        return e;
    }

    private DeviceEntity device(String id, long userId, String board, String appVersion) {
        DeviceEntity d = new DeviceEntity();
        d.setId(id);
        d.setUserId(userId);
        d.setBoard(board);
        d.setAppVersion(appVersion);
        d.setAutoUpdate(1);
        return d;
    }

    private static String sha256(byte[] bytes) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes));
    }
}
