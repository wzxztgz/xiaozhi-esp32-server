package xiaozhi.modules.device.service.impl;

import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.nio.file.StandardCopyOption;
import java.security.DigestInputStream;
import java.security.MessageDigest;
import java.util.ArrayList;
import java.util.Collections;
import java.util.Comparator;
import java.util.Date;
import java.util.HashMap;
import java.util.HexFormat;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.regex.Pattern;
import java.util.stream.Collectors;

import org.apache.commons.lang3.StringUtils;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.HttpMethod;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionSynchronization;
import org.springframework.transaction.support.TransactionSynchronizationManager;
import org.springframework.web.client.RestTemplate;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.metadata.IPage;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import lombok.extern.slf4j.Slf4j;
import xiaozhi.common.constant.Constant;
import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.common.page.PageData;
import xiaozhi.modules.device.dao.DeviceDao;
import xiaozhi.modules.device.dao.OtaReleaseDao;
import xiaozhi.modules.device.dao.OtaReleaseTargetDao;
import xiaozhi.modules.device.dto.OtaReleaseCreateDTO;
import xiaozhi.modules.device.dto.OtaReleasePublishDTO;
import xiaozhi.modules.device.dto.OtaReleaseUpdateDTO;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.device.entity.OtaReleaseEntity;
import xiaozhi.modules.device.entity.OtaReleaseTargetEntity;
import xiaozhi.modules.device.service.OtaReleaseNotifier;
import xiaozhi.modules.device.service.OtaReleaseService;
import xiaozhi.modules.device.utils.OtaVersionUtils;
import xiaozhi.modules.device.vo.OtaReleaseProgressVO;
import xiaozhi.modules.device.vo.OtaReleaseVO;
import xiaozhi.modules.device.vo.OtaUpstreamSyncResultVO;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.service.impl.SysUserServiceImpl;

@Slf4j
@Service
public class OtaReleaseServiceImpl implements OtaReleaseService {

    private static final Pattern SHA256_HEX = Pattern.compile("^[0-9a-fA-F]{64}$");

    private final OtaReleaseDao releaseDao;
    private final OtaReleaseTargetDao targetDao;
    private final DeviceDao deviceDao;
    private final SysUserDao sysUserDao;
    private final SysParamsService sysParamsService;
    private final RestTemplate restTemplate;
    private final ObjectMapper objectMapper;
    private final OtaReleaseNotifier notifier;
    private final Path uploadDir;

    @Autowired
    public OtaReleaseServiceImpl(
            OtaReleaseDao releaseDao,
            OtaReleaseTargetDao targetDao,
            DeviceDao deviceDao,
            SysUserDao sysUserDao,
            SysParamsService sysParamsService,
            RestTemplate restTemplate,
            ObjectMapper objectMapper,
            OtaReleaseNotifier notifier) {
        this(releaseDao, targetDao, deviceDao, sysUserDao, sysParamsService,
                restTemplate, objectMapper, notifier, Paths.get("uploadfile"));
    }

    OtaReleaseServiceImpl(
            OtaReleaseDao releaseDao,
            OtaReleaseTargetDao targetDao,
            DeviceDao deviceDao,
            SysUserDao sysUserDao,
            SysParamsService sysParamsService,
            RestTemplate restTemplate,
            ObjectMapper objectMapper,
            OtaReleaseNotifier notifier,
            Path uploadDir) {
        this.releaseDao = releaseDao;
        this.targetDao = targetDao;
        this.deviceDao = deviceDao;
        this.sysUserDao = sysUserDao;
        this.sysParamsService = sysParamsService;
        this.restTemplate = restTemplate;
        this.objectMapper = objectMapper;
        this.notifier = notifier;
        this.uploadDir = uploadDir;
    }

    @Override
    public PageData<OtaReleaseVO> page(Map<String, Object> params) {
        long curPage = parseLongParam(params.get(Constant.PAGE), 1L);
        long limit = parseLongParam(params.get(Constant.LIMIT), 10L);

        String keyword = params.get("keyword") != null
                ? String.valueOf(params.get("keyword")).trim()
                : (params.get("firmwareName") != null ? String.valueOf(params.get("firmwareName")).trim() : "");
        String type = params.get("type") != null ? String.valueOf(params.get("type")).trim() : "";
        String status = params.get("status") != null ? String.valueOf(params.get("status")).trim() : "";

        QueryWrapper<OtaReleaseEntity> wrapper = new QueryWrapper<>();
        if (StringUtils.isNotBlank(keyword)) {
            wrapper.and(w -> w.like("release_name", keyword)
                    .or().like("version", keyword)
                    .or().like("type", keyword));
        }
        if (StringUtils.isNotBlank(type)) {
            wrapper.eq("type", type);
        }
        if (StringUtils.isNotBlank(status)) {
            wrapper.eq("status", status);
        }
        wrapper.orderByDesc("create_date").orderByDesc("update_date");

        IPage<OtaReleaseEntity> page = releaseDao.selectPage(new Page<>(curPage, limit), wrapper);
        List<OtaReleaseEntity> records = page.getRecords();
        Map<String, List<Long>> targetsByRelease = loadTargetsMap(records);

        List<OtaReleaseVO> list = records.stream()
                .map(r -> toVO(r, targetsByRelease.getOrDefault(r.getId(), Collections.emptyList())))
                .toList();
        return new PageData<>(list, page.getTotal());
    }

    @Override
    public OtaReleaseVO getDetail(String id) {
        OtaReleaseEntity entity = releaseDao.selectById(id);
        if (entity == null) {
            throw new RenException(ErrorCode.OTA_RELEASE_NOT_FOUND);
        }
        List<Long> targets = loadTargetsForRelease(entity.getId());
        return toVO(entity, targets);
    }

    @Override
    public OtaReleaseEntity getById(String id) {
        return releaseDao.selectById(id);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public OtaReleaseVO createDraftFromUpload(OtaReleaseCreateDTO dto) {
        String type = StringUtils.trimToEmpty(dto.getType());
        String version = StringUtils.trimToEmpty(dto.getVersion());
        String releaseName = StringUtils.trimToEmpty(dto.getReleaseName());
        String firmwarePath = StringUtils.trimToEmpty(dto.getFirmwarePath());

        if (!OtaVersionUtils.isValidNumericVersion(version)) {
            throw new RenException(ErrorCode.PARAMS_GET_ERROR, "版本号格式不正确，仅支持纯数字点分格式如 1.6.6");
        }

        assertVersionHigherThanPublished(type, version);
        assertNoDuplicateTypeVersion(type, version);

        Path resolved = resolveExistingFirmwarePath(firmwarePath);
        FileDigest digest = computeSha256AndSize(resolved);

        Date now = new Date();
        OtaReleaseEntity entity = new OtaReleaseEntity();
        entity.setId(UUID.randomUUID().toString().replace("-", ""));
        entity.setReleaseName(StringUtils.isNotBlank(releaseName) ? releaseName : (type + "_" + version));
        entity.setType(type);
        entity.setVersion(version);
        entity.setFirmwarePath(firmwarePath);
        entity.setSize(digest.size());
        entity.setSha256(digest.sha256());
        entity.setSource(OtaReleaseEntity.SOURCE_UPLOAD);
        entity.setStatus(OtaReleaseEntity.STATUS_DRAFT);
        entity.setAudienceType(OtaReleaseEntity.AUDIENCE_ALL);
        entity.setRemark(dto.getRemark());
        entity.setCreateDate(now);
        entity.setUpdateDate(now);

        releaseDao.insert(entity);
        return toVO(entity, Collections.emptyList());
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public OtaReleaseVO updateDraft(String id, OtaReleaseUpdateDTO dto) {
        OtaReleaseEntity entity = releaseDao.selectById(id);
        if (entity == null) {
            throw new RenException(ErrorCode.OTA_RELEASE_NOT_FOUND);
        }
        if (OtaReleaseEntity.STATUS_ENDED.equals(entity.getStatus())) {
            throw new RenException(ErrorCode.OTA_RELEASE_STATUS_INVALID);
        }
        if (dto.getReleaseName() != null && StringUtils.isNotBlank(dto.getReleaseName())) {
            entity.setReleaseName(dto.getReleaseName().trim());
        }
        if (dto.getRemark() != null) {
            entity.setRemark(dto.getRemark());
        }
        entity.setUpdateDate(new Date());
        releaseDao.updateById(entity);
        return toVO(entity, loadTargetsForRelease(entity.getId()));
    }

    @Override
    public OtaUpstreamSyncResultVO syncFromUpstream() {
        String manifestUrl = sysParamsService.getValue(Constant.OTA_UPSTREAM_MANIFEST_URL, true);
        if (StringUtils.isBlank(manifestUrl) || "null".equalsIgnoreCase(manifestUrl.trim())) {
            throw new RenException(ErrorCode.OTA_UPSTREAM_URL_NOT_CONFIGURED);
        }
        return syncFromManifestUrl(manifestUrl.trim());
    }

    public OtaUpstreamSyncResultVO syncFromManifestUrl(String manifestUrl) {
        OtaUpstreamSyncResultVO result = new OtaUpstreamSyncResultVO();
        String body = restTemplate.getForObject(manifestUrl, String.class);
        if (StringUtils.isBlank(body)) {
            result.setFailedCount(1);
            result.getMessages().add("上游清单内容为空");
            return result;
        }

        JsonNode root;
        try {
            root = objectMapper.readTree(body);
        } catch (Exception e) {
            result.setFailedCount(1);
            result.getMessages().add("上游清单 JSON 解析失败: " + e.getMessage());
            return result;
        }

        JsonNode items = extractItemsNode(root);
        if (items == null || !items.isArray()) {
            result.setFailedCount(1);
            result.getMessages().add("上游清单缺少固件数组字段");
            return result;
        }

        for (JsonNode item : items) {
            processUpstreamItem(item, result);
        }
        return result;
    }

    private void processUpstreamItem(JsonNode item, OtaUpstreamSyncResultVO result) {
        String type = textOf(item, "type");
        String version = textOf(item, "version");
        String url = textOf(item, "url");
        String expectedSha256 = textOf(item, "sha256").toLowerCase(Locale.ROOT);
        String name = textOf(item, "name");
        if (StringUtils.isBlank(name)) {
            name = textOf(item, "releaseName");
        }
        String remark = textOf(item, "remark");

        if (StringUtils.isBlank(type) || StringUtils.isBlank(version)
                || StringUtils.isBlank(url) || !SHA256_HEX.matcher(expectedSha256).matches()) {
            result.setFailedCount(result.getFailedCount() + 1);
            result.getMessages().add("跳过字段不完整或SHA-256无效的条目: " + type + "_" + version);
            return;
        }
        if (!OtaVersionUtils.isValidNumericVersion(version)) {
            result.setFailedCount(result.getFailedCount() + 1);
            result.getMessages().add("跳过非纯数字版本号条目: " + type + "_" + version);
            return;
        }

        OtaReleaseEntity published = findPublishedRelease(type);
        if (published != null && !OtaVersionUtils.isHigherVersion(version, published.getVersion())) {
            result.setSkippedCount(result.getSkippedCount() + 1);
            result.getMessages().add("跳过 " + type + " " + version + "：未高于当前投放版本 " + published.getVersion());
            return;
        }
        if (existsTypeVersion(type, version)) {
            result.setSkippedCount(result.getSkippedCount() + 1);
            result.getMessages().add("跳过 " + type + " " + version + "：发布单已存在");
            return;
        }

        try {
            DownloadedFirmware downloaded = downloadAndVerify(url, expectedSha256);
            Date now = new Date();
            OtaReleaseEntity entity = new OtaReleaseEntity();
            entity.setId(UUID.randomUUID().toString().replace("-", ""));
            entity.setReleaseName(StringUtils.isNotBlank(name) ? name : (type + "_" + version));
            entity.setType(type);
            entity.setVersion(version);
            entity.setFirmwarePath(downloaded.relativePath());
            entity.setSize(downloaded.size());
            entity.setSha256(expectedSha256);
            entity.setSource(OtaReleaseEntity.SOURCE_UPSTREAM);
            entity.setSourceUrl(url);
            entity.setStatus(OtaReleaseEntity.STATUS_DRAFT);
            entity.setAudienceType(OtaReleaseEntity.AUDIENCE_ALL);
            entity.setRemark(remark);
            entity.setCreateDate(now);
            entity.setUpdateDate(now);
            releaseDao.insert(entity);

            result.setSyncedCount(result.getSyncedCount() + 1);
            result.getMessages().add("已生成草稿: " + type + " " + version);
        } catch (Exception e) {
            log.warn("上游固件同步失败 type={} version={} url={}: {}", type, version, url, e.getMessage());
            result.setFailedCount(result.getFailedCount() + 1);
            result.getMessages().add("同步失败 " + type + " " + version + ": " + e.getMessage());
        }
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public OtaReleaseVO publish(String id, OtaReleasePublishDTO dto) {
        OtaReleaseEntity entity = releaseDao.selectById(id);
        if (entity == null) {
            throw new RenException(ErrorCode.OTA_RELEASE_NOT_FOUND);
        }
        if (OtaReleaseEntity.STATUS_ENDED.equals(entity.getStatus())) {
            throw new RenException(ErrorCode.OTA_RELEASE_STATUS_INVALID);
        }

        String audienceType = dto != null && StringUtils.isNotBlank(dto.getAudienceType())
                ? dto.getAudienceType().trim().toLowerCase(Locale.ROOT)
                : OtaReleaseEntity.AUDIENCE_ALL;
        if (!OtaReleaseEntity.AUDIENCE_ALL.equals(audienceType)
                && !OtaReleaseEntity.AUDIENCE_USERS.equals(audienceType)) {
            throw new RenException(ErrorCode.PARAMS_GET_ERROR);
        }

        List<Long> targetUserIds = Collections.emptyList();
        if (OtaReleaseEntity.AUDIENCE_USERS.equals(audienceType)) {
            Set<Long> dedup = new LinkedHashSet<>();
            if (dto != null && dto.getUserIds() != null) {
                for (Long uid : dto.getUserIds()) {
                    if (uid != null) {
                        dedup.add(uid);
                    }
                }
            }
            if (dedup.isEmpty()) {
                throw new RenException(ErrorCode.OTA_RELEASE_AUDIENCE_EMPTY);
            }
            targetUserIds = new ArrayList<>(dedup);
        }

        Date now = new Date();
        // 同板型同时只有一个投放中的版本：将其他正在投放的版本改为暂停（保留文件便于回退）
        List<OtaReleaseEntity> activeOthers = releaseDao.selectList(
                new QueryWrapper<OtaReleaseEntity>()
                        .eq("type", entity.getType())
                        .eq("status", OtaReleaseEntity.STATUS_PUBLISHED)
                        .ne("id", entity.getId()));
        if (activeOthers != null) {
            for (OtaReleaseEntity other : activeOthers) {
                other.setStatus(OtaReleaseEntity.STATUS_PAUSED);
                other.setUpdateDate(now);
                releaseDao.updateById(other);
            }
        }

        // 重建受众账号表
        targetDao.delete(new QueryWrapper<OtaReleaseTargetEntity>().eq("release_id", entity.getId()));
        for (Long userId : targetUserIds) {
            OtaReleaseTargetEntity target = new OtaReleaseTargetEntity();
            target.setId(UUID.randomUUID().toString().replace("-", ""));
            target.setReleaseId(entity.getId());
            target.setUserId(userId);
            target.setCreateDate(now);
            targetDao.insert(target);
        }

        entity.setStatus(OtaReleaseEntity.STATUS_PUBLISHED);
        entity.setAudienceType(audienceType);
        entity.setPublishedAt(now);
        entity.setUpdateDate(now);
        releaseDao.updateById(entity);

        notifyAfterCommit(entity);
        return toVO(entity, targetUserIds);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public OtaReleaseVO pause(String id) {
        OtaReleaseEntity entity = releaseDao.selectById(id);
        if (entity == null) {
            throw new RenException(ErrorCode.OTA_RELEASE_NOT_FOUND);
        }
        if (OtaReleaseEntity.STATUS_ENDED.equals(entity.getStatus())
                || OtaReleaseEntity.STATUS_DRAFT.equals(entity.getStatus())) {
            throw new RenException(ErrorCode.OTA_RELEASE_STATUS_INVALID);
        }
        entity.setStatus(OtaReleaseEntity.STATUS_PAUSED);
        entity.setUpdateDate(new Date());
        releaseDao.updateById(entity);
        return toVO(entity, loadTargetsForRelease(entity.getId()));
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public OtaReleaseVO end(String id) {
        OtaReleaseEntity entity = releaseDao.selectById(id);
        if (entity == null) {
            throw new RenException(ErrorCode.OTA_RELEASE_NOT_FOUND);
        }
        entity.setStatus(OtaReleaseEntity.STATUS_ENDED);
        entity.setUpdateDate(new Date());
        releaseDao.updateById(entity);
        return toVO(entity, loadTargetsForRelease(entity.getId()));
    }

    @Override
    public OtaReleaseEntity findActiveReleaseForDevice(String type, Long userId) {
        if (StringUtils.isBlank(type)) {
            return null;
        }
        OtaReleaseEntity published = findPublishedRelease(type);
        if (published == null) {
            return null;
        }
        if (OtaReleaseEntity.AUDIENCE_ALL.equalsIgnoreCase(published.getAudienceType())) {
            return published;
        }
        if (OtaReleaseEntity.AUDIENCE_USERS.equalsIgnoreCase(published.getAudienceType())) {
            if (userId == null) {
                return null;
            }
            Long count = targetDao.selectCount(new QueryWrapper<OtaReleaseTargetEntity>()
                    .eq("release_id", published.getId())
                    .eq("user_id", userId));
            return count != null && count > 0 ? published : null;
        }
        return null;
    }

    @Override
    public OtaReleaseProgressVO getProgress(String releaseId) {
        OtaReleaseEntity release = releaseDao.selectById(releaseId);
        if (release == null) {
            throw new RenException(ErrorCode.OTA_RELEASE_NOT_FOUND);
        }

        OtaReleaseProgressVO vo = new OtaReleaseProgressVO();
        vo.setReleaseId(release.getId());
        vo.setReleaseName(release.getReleaseName());
        vo.setType(release.getType());
        vo.setVersion(release.getVersion());
        vo.setStatus(release.getStatus());
        vo.setAudienceType(release.getAudienceType());

        List<Long> targetUserIds = OtaReleaseEntity.AUDIENCE_USERS.equalsIgnoreCase(release.getAudienceType())
                ? loadTargetsForRelease(release.getId())
                : Collections.emptyList();

        if (OtaReleaseEntity.AUDIENCE_USERS.equalsIgnoreCase(release.getAudienceType()) && targetUserIds.isEmpty()) {
            return vo;
        }

        QueryWrapper<DeviceEntity> deviceQuery = new QueryWrapper<DeviceEntity>()
                .eq("board", release.getType())
                .isNotNull("user_id");
        if (OtaReleaseEntity.AUDIENCE_USERS.equalsIgnoreCase(release.getAudienceType())) {
            deviceQuery.in("user_id", targetUserIds);
        }
        List<DeviceEntity> devices = deviceDao.selectList(deviceQuery);
        if (devices == null) {
            devices = Collections.emptyList();
        }

        Map<Long, List<DeviceEntity>> devicesByUser = new LinkedHashMap<>();
        if (OtaReleaseEntity.AUDIENCE_USERS.equalsIgnoreCase(release.getAudienceType())) {
            for (Long uid : targetUserIds) {
                devicesByUser.put(uid, new ArrayList<>());
            }
        }
        for (DeviceEntity device : devices) {
            if (device.getUserId() == null) {
                continue;
            }
            devicesByUser.computeIfAbsent(device.getUserId(), k -> new ArrayList<>()).add(device);
        }

        if (devicesByUser.isEmpty()) {
            return vo;
        }

        Map<Long, SysUserEntity> userMap = new HashMap<>();
        List<SysUserEntity> users = sysUserDao.selectBatchIds(devicesByUser.keySet());
        if (users != null) {
            for (SysUserEntity u : users) {
                userMap.put(u.getId(), u);
            }
        }

        int totalTarget = 0;
        int totalUpgraded = 0;
        int totalPending = 0;
        List<OtaReleaseProgressVO.AccountProgressVO> accountList = new ArrayList<>();

        for (Map.Entry<Long, List<DeviceEntity>> entry : devicesByUser.entrySet()) {
            Long uid = entry.getKey();
            List<DeviceEntity> userDevices = entry.getValue();
            // 已升级：必须精确等于本发布单版本。
            // 待升级：当前版本严格低于本发布单（才会被 buildFirmwareInfo 下发）。
            // 版本更高或无法比较的设备不计入本发布单进度，避免 1.0.x 被 0.0.0.4 误判为已达标。
            int upgradedCount = 0;
            int pendingCount = 0;
            for (DeviceEntity d : userDevices) {
                if (OtaVersionUtils.isSameVersion(d.getAppVersion(), release.getVersion())) {
                    upgradedCount++;
                } else if (OtaVersionUtils.isHigherVersion(release.getVersion(), d.getAppVersion())) {
                    pendingCount++;
                }
            }
            int targetCount = upgradedCount + pendingCount;
            if (targetCount == 0) {
                continue;
            }

            OtaReleaseProgressVO.AccountProgressVO ap = new OtaReleaseProgressVO.AccountProgressVO();
            ap.setUserId(uid);
            SysUserEntity user = userMap.get(uid);
            ap.setUsername(user != null ? user.getUsername() : String.valueOf(uid));
            ap.setMaskedMobile(user != null ? SysUserServiceImpl.maskMobile(user.getMobile()) : null);
            ap.setTargetCount(targetCount);
            ap.setUpgradedCount(upgradedCount);
            ap.setPendingCount(pendingCount);
            accountList.add(ap);

            totalTarget += targetCount;
            totalUpgraded += upgradedCount;
            totalPending += pendingCount;
        }

        accountList.sort(Comparator.comparingInt(OtaReleaseProgressVO.AccountProgressVO::getPendingCount).reversed()
                .thenComparing(OtaReleaseProgressVO.AccountProgressVO::getUserId));
        vo.setTotalTargetCount(totalTarget);
        vo.setTotalUpgradedCount(totalUpgraded);
        vo.setTotalPendingCount(totalPending);
        vo.setAccounts(accountList);
        return vo;
    }

    private void notifyAfterCommit(OtaReleaseEntity publishedRelease) {
        if (notifier == null) {
            return;
        }
        if (TransactionSynchronizationManager.isSynchronizationActive()) {
            TransactionSynchronizationManager.registerSynchronization(new TransactionSynchronization() {
                @Override
                public void afterCommit() {
                    notifier.onPublished(publishedRelease);
                }
            });
        } else {
            notifier.onPublished(publishedRelease);
        }
    }

    private OtaReleaseEntity findPublishedRelease(String type) {
        QueryWrapper<OtaReleaseEntity> wrapper = new QueryWrapper<OtaReleaseEntity>()
                .eq("type", type)
                .eq("status", OtaReleaseEntity.STATUS_PUBLISHED)
                .orderByDesc("published_at")
                .orderByDesc("update_date")
                .last("LIMIT 1");
        return releaseDao.selectOne(wrapper);
    }

    private void assertVersionHigherThanPublished(String type, String version) {
        OtaReleaseEntity published = findPublishedRelease(type);
        if (published != null && !OtaVersionUtils.isHigherVersion(version, published.getVersion())) {
            throw new RenException(ErrorCode.OTA_RELEASE_VERSION_NOT_HIGHER);
        }
    }

    private void assertNoDuplicateTypeVersion(String type, String version) {
        if (existsTypeVersion(type, version)) {
            throw new RenException(ErrorCode.OTA_RELEASE_DUPLICATE);
        }
    }

    private boolean existsTypeVersion(String type, String version) {
        Long count = releaseDao.selectCount(new QueryWrapper<OtaReleaseEntity>()
                .eq("type", type)
                .eq("version", version));
        return count != null && count > 0;
    }

    private DownloadedFirmware downloadAndVerify(String url, String expectedSha256) throws IOException {
        Files.createDirectories(uploadDir);
        String fileName = expectedSha256 + ".bin";
        Path finalPath = uploadDir.resolve(fileName);
        if (Files.exists(finalPath) && Files.isRegularFile(finalPath)) {
            FileDigest existing = computeSha256AndSize(finalPath);
            if (expectedSha256.equalsIgnoreCase(existing.sha256())) {
                return new DownloadedFirmware(toStoredPath(fileName), existing.size());
            }
        }

        Path tempFile = Files.createTempFile(uploadDir, "ota-sync-", ".tmp");
        try {
            FileDigest digest = restTemplate.execute(url, HttpMethod.GET, null, response -> {
                if (!response.getStatusCode().is2xxSuccessful()) {
                    throw new IOException("HTTP " + response.getStatusCode().value());
                }
                try (InputStream in = response.getBody();
                        OutputStream out = Files.newOutputStream(tempFile)) {
                    MessageDigest md = MessageDigest.getInstance("SHA-256");
                    byte[] buffer = new byte[8192];
                    long total = 0;
                    int n;
                    while ((n = in.read(buffer)) != -1) {
                        md.update(buffer, 0, n);
                        out.write(buffer, 0, n);
                        total += n;
                    }
                    return new FileDigest(HexFormat.of().formatHex(md.digest()), total);
                } catch (IOException e) {
                    throw e;
                } catch (Exception e) {
                    throw new IOException(e);
                }
            });

            if (digest == null || digest.size() <= 0) {
                throw new IOException("下载的固件文件为空");
            }
            if (!expectedSha256.equalsIgnoreCase(digest.sha256())) {
                throw new IOException("SHA-256 校验不匹配");
            }
            Files.move(tempFile, finalPath, StandardCopyOption.REPLACE_EXISTING);
            return new DownloadedFirmware(toStoredPath(fileName), digest.size());
        } catch (IOException e) {
            Files.deleteIfExists(tempFile);
            throw e;
        } catch (RuntimeException e) {
            Files.deleteIfExists(tempFile);
            throw new IOException(e.getMessage(), e);
        }
    }

    private String toStoredPath(String fileName) {
        return uploadDir.resolve(fileName).toString();
    }

    private Path resolveExistingFirmwarePath(String firmwarePath) {
        Path candidate = Paths.get(firmwarePath);
        if (!candidate.isAbsolute()) {
            Path inWorkingDir = Paths.get(System.getProperty("user.dir")).resolve(firmwarePath).normalize();
            if (Files.exists(inWorkingDir) && Files.isRegularFile(inWorkingDir)) {
                return inWorkingDir;
            }
            Path inUploadDir = uploadDir.resolve(candidate.getFileName()).normalize();
            if (Files.exists(inUploadDir) && Files.isRegularFile(inUploadDir)) {
                return inUploadDir;
            }
        } else if (Files.exists(candidate) && Files.isRegularFile(candidate)) {
            return candidate;
        }
        throw new RenException(ErrorCode.UPLOAD_FILE_ERROR, "固件文件不存在: " + firmwarePath);
    }

    private FileDigest computeSha256AndSize(Path path) {
        try (InputStream fis = Files.newInputStream(path);
                DigestInputStream dis = new DigestInputStream(fis, MessageDigest.getInstance("SHA-256"))) {
            byte[] buffer = new byte[8192];
            long total = 0;
            int n;
            while ((n = dis.read(buffer)) != -1) {
                total += n;
            }
            String hex = HexFormat.of().formatHex(dis.getMessageDigest().digest());
            return new FileDigest(hex, total);
        } catch (Exception e) {
            throw new RenException(ErrorCode.UPLOAD_FILE_ERROR, "计算固件校验值失败: " + e.getMessage());
        }
    }

    private JsonNode extractItemsNode(JsonNode root) {
        if (root == null) {
            return null;
        }
        if (root.isArray()) {
            return root;
        }
        if (root.has("items") && root.get("items").isArray()) {
            return root.get("items");
        }
        if (root.has("releases") && root.get("releases").isArray()) {
            return root.get("releases");
        }
        return null;
    }

    private static String textOf(JsonNode node, String field) {
        if (node == null || !node.has(field) || node.get(field).isNull()) {
            return "";
        }
        return StringUtils.trimToEmpty(node.get(field).asText());
    }

    private Map<String, List<Long>> loadTargetsMap(List<OtaReleaseEntity> releases) {
        if (releases == null || releases.isEmpty()) {
            return Collections.emptyMap();
        }
        List<String> ids = releases.stream().map(OtaReleaseEntity::getId).toList();
        List<OtaReleaseTargetEntity> targets = targetDao.selectList(
                new QueryWrapper<OtaReleaseTargetEntity>().in("release_id", ids));
        if (targets == null || targets.isEmpty()) {
            return Collections.emptyMap();
        }
        return targets.stream().collect(Collectors.groupingBy(
                OtaReleaseTargetEntity::getReleaseId,
                Collectors.mapping(OtaReleaseTargetEntity::getUserId, Collectors.toList())));
    }

    private List<Long> loadTargetsForRelease(String releaseId) {
        List<OtaReleaseTargetEntity> targets = targetDao.selectList(
                new QueryWrapper<OtaReleaseTargetEntity>().eq("release_id", releaseId));
        if (targets == null || targets.isEmpty()) {
            return Collections.emptyList();
        }
        return targets.stream().map(OtaReleaseTargetEntity::getUserId).toList();
    }

    private OtaReleaseVO toVO(OtaReleaseEntity entity, List<Long> targetUserIds) {
        OtaReleaseVO vo = new OtaReleaseVO();
        vo.setId(entity.getId());
        vo.setReleaseName(entity.getReleaseName());
        vo.setType(entity.getType());
        vo.setVersion(entity.getVersion());
        vo.setFirmwarePath(entity.getFirmwarePath());
        vo.setSize(entity.getSize());
        vo.setSha256(entity.getSha256());
        vo.setSource(entity.getSource());
        vo.setSourceUrl(entity.getSourceUrl());
        vo.setStatus(entity.getStatus());
        vo.setAudienceType(entity.getAudienceType());
        vo.setTargetUserIds(targetUserIds == null ? Collections.emptyList() : targetUserIds);
        vo.setRemark(entity.getRemark());
        vo.setPublishedAt(entity.getPublishedAt());
        vo.setCreateDate(entity.getCreateDate());
        vo.setUpdateDate(entity.getUpdateDate());
        return vo;
    }

    private long parseLongParam(Object val, long defaultVal) {
        if (val == null) {
            return defaultVal;
        }
        try {
            long parsed = Long.parseLong(String.valueOf(val).trim());
            return parsed > 0 ? parsed : defaultVal;
        } catch (NumberFormatException e) {
            return defaultVal;
        }
    }

    private record FileDigest(String sha256, long size) {
    }

    private record DownloadedFirmware(String relativePath, long size) {
    }
}
