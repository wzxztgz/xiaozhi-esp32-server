package xiaozhi.modules.device.controller;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.List;
import java.util.Map;
import java.util.Optional;
import java.util.UUID;

import org.apache.commons.lang3.StringUtils;
import org.apache.shiro.authz.annotation.RequiresPermissions;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.core.io.FileSystemResource;
import org.springframework.core.io.Resource;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;
import org.springframework.web.multipart.MultipartFile;

import cn.hutool.crypto.digest.DigestUtil;
import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.Parameters;
import io.swagger.v3.oas.annotations.tags.Tag;
import jakarta.validation.Valid;
import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import xiaozhi.common.constant.Constant;
import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.page.PageData;
import xiaozhi.common.redis.RedisKeys;
import xiaozhi.common.redis.RedisUtils;
import xiaozhi.common.utils.Result;
import xiaozhi.common.validator.ValidatorUtils;
import xiaozhi.modules.device.dto.OtaReleaseCreateDTO;
import xiaozhi.modules.device.dto.OtaReleasePublishDTO;
import xiaozhi.modules.device.dto.OtaReleaseUpdateDTO;
import xiaozhi.modules.device.entity.OtaEntity;
import xiaozhi.modules.device.entity.OtaReleaseEntity;
import xiaozhi.modules.device.service.OtaReleaseService;
import xiaozhi.modules.device.service.OtaService;
import xiaozhi.modules.device.vo.OtaReleaseProgressVO;
import xiaozhi.modules.device.vo.OtaReleaseVO;
import xiaozhi.modules.device.vo.OtaUpstreamSyncResultVO;
import xiaozhi.modules.security.user.SecurityUser;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.service.SysParamsService;

@Tag(name = "固件升级管理", description = "OTA 相关接口")
@Slf4j
@RestController
@RequiredArgsConstructor
@RequestMapping("/otaMag")
public class OTAMagController {
    public static final String RELEASE_PREFIX = "release:";
    private static final String FILE_PREFIX = "file:";

    private static final Logger logger = LoggerFactory.getLogger(OTAMagController.class);
    private final OtaService otaService;
    private final OtaReleaseService otaReleaseService;
    private final RedisUtils redisUtils;
    private final SysParamsService sysParamsService;

    @GetMapping("/releases")
    @Operation(summary = "分页查询 OTA 固件发布单")
    @Parameters({
            @Parameter(name = Constant.PAGE, description = "当前页码，从1开始", required = true),
            @Parameter(name = Constant.LIMIT, description = "每页显示记录数", required = true)
    })
    @RequiresPermissions("sys:role:superAdmin")
    public Result<PageData<OtaReleaseVO>> pageReleases(
            @Parameter(hidden = true) @RequestParam Map<String, Object> params) {
        return new Result<PageData<OtaReleaseVO>>().ok(otaReleaseService.page(params));
    }

    @GetMapping("/releases/{id}")
    @Operation(summary = "查询单个 OTA 固件发布单详情")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaReleaseVO> getRelease(@PathVariable("id") String id) {
        return new Result<OtaReleaseVO>().ok(otaReleaseService.getDetail(id));
    }

    @PostMapping("/releases")
    @Operation(summary = "从上传文件创建 OTA 固件发布草稿")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaReleaseVO> createRelease(@Valid @RequestBody OtaReleaseCreateDTO dto) {
        return new Result<OtaReleaseVO>().ok(otaReleaseService.createDraftFromUpload(dto));
    }

    @PutMapping("/releases/{id}")
    @Operation(summary = "编辑 OTA 固件发布单备注与名称")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaReleaseVO> updateRelease(
            @PathVariable("id") String id,
            @RequestBody OtaReleaseUpdateDTO dto) {
        return new Result<OtaReleaseVO>().ok(otaReleaseService.updateDraft(id, dto));
    }

    @PostMapping("/releases/sync")
    @Operation(summary = "从上游清单同步固件生成发布草稿")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaUpstreamSyncResultVO> syncUpstream() {
        return new Result<OtaUpstreamSyncResultVO>().ok(otaReleaseService.syncFromUpstream());
    }

    @PostMapping("/releases/{id}/publish")
    @Operation(summary = "投放 OTA 固件发布单")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaReleaseVO> publishRelease(
            @PathVariable("id") String id,
            @RequestBody(required = false) OtaReleasePublishDTO dto) {
        return new Result<OtaReleaseVO>().ok(otaReleaseService.publish(id, dto));
    }

    @PostMapping("/releases/{id}/pause")
    @Operation(summary = "暂停 OTA 固件发布单")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaReleaseVO> pauseRelease(@PathVariable("id") String id) {
        return new Result<OtaReleaseVO>().ok(otaReleaseService.pause(id));
    }

    @PostMapping("/releases/{id}/end")
    @Operation(summary = "结束 OTA 固件发布单")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaReleaseVO> endRelease(@PathVariable("id") String id) {
        return new Result<OtaReleaseVO>().ok(otaReleaseService.end(id));
    }

    @GetMapping("/releases/{id}/progress")
    @Operation(summary = "按账号汇总 OTA 发布单升级进度")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaReleaseProgressVO> getReleaseProgress(@PathVariable("id") String id) {
        return new Result<OtaReleaseProgressVO>().ok(otaReleaseService.getProgress(id));
    }

    @GetMapping("/releases/{id}/download-url")
    @Operation(summary = "获取 OTA 发布单临时下载凭证")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<String> getReleaseDownloadUrl(@PathVariable("id") String id) {
        OtaReleaseEntity release = otaReleaseService.getById(id);
        if (release == null) {
            return new Result<String>().error(ErrorCode.OTA_RELEASE_NOT_FOUND);
        }
        String uuid = UUID.randomUUID().toString();
        redisUtils.set(RedisKeys.getOtaIdKey(uuid), RELEASE_PREFIX + id);
        return new Result<String>().ok(uuid);
    }

    @GetMapping
    @Operation(summary = "分页查询历史 OTA 固件信息（只读）")
    @Parameters({
            @Parameter(name = Constant.PAGE, description = "当前页码，从1开始", required = true),
            @Parameter(name = Constant.LIMIT, description = "每页显示记录数", required = true)
    })
    @RequiresPermissions("sys:role:superAdmin")
    public Result<PageData<OtaEntity>> page(@Parameter(hidden = true) @RequestParam Map<String, Object> params) {
        ValidatorUtils.validateEntity(params);
        PageData<OtaEntity> page = otaService.page(params);
        return new Result<PageData<OtaEntity>>().ok(page);
    }

    @GetMapping("{id}")
    @Operation(summary = "查询历史 OTA 固件信息（只读）")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<OtaEntity> get(@PathVariable("id") String id) {
        OtaEntity data = otaService.selectById(id);
        return new Result<OtaEntity>().ok(data);
    }

    @GetMapping("/getDownloadUrl/{id}")
    @Operation(summary = "获取历史 OTA 固件下载链接")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<String> getDownloadUrl(@PathVariable("id") String id) {
        String uuid = UUID.randomUUID().toString();
        redisUtils.set(RedisKeys.getOtaIdKey(uuid), id);
        return new Result<String>().ok(uuid);
    }

    @GetMapping("/download/{uuid}")
    @Operation(summary = "流式下载固件文件")
    public ResponseEntity<Resource> downloadFirmware(@PathVariable("uuid") String uuid) {
        String id = (String) redisUtils.get(RedisKeys.getOtaIdKey(uuid));
        if (StringUtils.isBlank(id)) {
            return ResponseEntity.notFound().build();
        }

        // 检查下载次数
        String downloadCountKey = RedisKeys.getOtaDownloadCountKey(uuid);
        Integer downloadCount = (Integer) Optional.ofNullable(redisUtils.get(downloadCountKey)).orElse(0);

        // 如果下载次数超过3次，返回404
        if (downloadCount >= 3) {
            redisUtils.delete(List.of(downloadCountKey, RedisKeys.getOtaIdKey(uuid)));
            logger.warn("Download limit exceeded for UUID: {}", uuid);
            return ResponseEntity.notFound().build();
        }

        redisUtils.set(downloadCountKey, downloadCount + 1);

        try {
            FirmwareFileMeta meta = resolveDownloadMeta(id);
            if (meta == null || StringUtils.isBlank(meta.firmwarePath())) {
                logger.warn("Firmware not found or path is empty for ID: {}", id);
                return ResponseEntity.notFound().build();
            }

            Path path = resolveFilePath(meta.firmwarePath());
            if (path == null) {
                logger.error("Firmware file not found for ID: {}, path: {}", id, meta.firmwarePath());
                return ResponseEntity.notFound().build();
            }

            String originalFilename = meta.type() + "_" + meta.version();
            if (meta.firmwarePath().contains(".")) {
                String extension = meta.firmwarePath().substring(meta.firmwarePath().lastIndexOf("."));
                originalFilename += extension;
            }
            String safeFilename = originalFilename.replaceAll("[^a-zA-Z0-9._-]", "_");
            long fileSize = Files.size(path);

            logger.info("Streaming firmware download for ID: {}, filename: {}, size: {} bytes",
                    id, safeFilename, fileSize);

            return ResponseEntity.ok()
                    .contentType(MediaType.APPLICATION_OCTET_STREAM)
                    .contentLength(fileSize)
                    .header(HttpHeaders.CONTENT_DISPOSITION, "attachment; filename=\"" + safeFilename + "\"")
                    .body(new FileSystemResource(path));
        } catch (IOException e) {
            logger.error("Error reading firmware file for ID: {}", id, e);
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR).build();
        } catch (Exception e) {
            logger.error("Unexpected error during firmware download for ID: {}", id, e);
            return ResponseEntity.status(HttpStatus.INTERNAL_SERVER_ERROR).build();
        }
    }

    @PostMapping("/upload")
    @Operation(summary = "上传固件文件")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<String> uploadFirmware(@RequestParam("file") MultipartFile file) {
        if (file.isEmpty()) {
            return new Result<String>().error("上传文件不能为空");
        }

        String originalFilename = file.getOriginalFilename();
        if (originalFilename == null || !originalFilename.contains(".")) {
            return new Result<String>().error("文件名不能为空");
        }

        String extension = originalFilename.substring(originalFilename.lastIndexOf(".")).toLowerCase();
        if (!extension.equals(".bin") && !extension.equals(".apk")) {
            return new Result<String>().error("只允许上传.bin和.apk格式的文件");
        }

        try {
            String md5 = calculateMD5(file);

            String uploadDir = "uploadfile";
            Path uploadPath = Paths.get(uploadDir);
            if (!Files.exists(uploadPath)) {
                Files.createDirectories(uploadPath);
            }

            String uniqueFileName = md5 + extension;
            Path filePath = uploadPath.resolve(uniqueFileName);

            if (Files.exists(filePath)) {
                return new Result<String>().ok(filePath.toString());
            }

            Files.copy(file.getInputStream(), filePath);
            return new Result<String>().ok(filePath.toString());
        } catch (IOException e) {
            return new Result<String>().error("文件上传失败：" + e.getMessage());
        }
    }

    @PostMapping("/uploadAssetsBin")
    @Operation(summary = "上传资源固件文件")
    @RequiresPermissions("sys:role:normal")
    public Result<String> uploadAssetsBin(@RequestParam("file") MultipartFile file) {
        String otaUrl = sysParamsService.getValue(Constant.SERVER_OTA, true);
        if (StringUtils.isBlank(otaUrl) || otaUrl.equals("null")) {
            return new Result<String>().error(ErrorCode.OTA_URL_EMPTY);
        }
        logger.info("username:{},uploadAssetsBin size: {}", SecurityUser.getUser().getUsername(), file.getSize());
        if (file.getSize() > 20 * 1024 * 1024) {
            return new Result<String>().error(ErrorCode.VOICE_CLONE_AUDIO_TOO_LARGE);
        }
        if (SecurityUser.getUser().getSuperAdmin() == SuperAdminEnum.NO.value()) {
            String uploadCountKey = RedisKeys.getOtaUploadCountKey(SecurityUser.getUser().getId());
            Integer uploadCount = (Integer) Optional.ofNullable(redisUtils.get(uploadCountKey)).orElse(0);
            if (uploadCount >= 50) {
                return new Result<String>().error(ErrorCode.OTA_UPLOAD_COUNT_EXCEED);
            }
            redisUtils.increment(RedisKeys.getOtaUploadCountKey(SecurityUser.getUser().getId()),
                    RedisUtils.DEFAULT_EXPIRE);
        }
        Result<String> result = uploadFirmware(file);

        if (StringUtils.isNotBlank(result.getData())) {
            String uuid = UUID.randomUUID().toString();
            redisUtils.set(RedisKeys.getOtaIdKey(uuid), FILE_PREFIX + result.getData());
            String downloadUrl = otaUrl.replace("/ota/", "/otaMag/download/") + uuid;
            result.setData(downloadUrl);
        }
        return result;
    }

    private FirmwareFileMeta resolveDownloadMeta(String id) {
        if (id.startsWith(FILE_PREFIX)) {
            return new FirmwareFileMeta(id.substring(FILE_PREFIX.length()), "assets", "1.0.0");
        }
        if (id.startsWith(RELEASE_PREFIX)) {
            OtaReleaseEntity release = otaReleaseService.getById(id.substring(RELEASE_PREFIX.length()));
            if (release == null) {
                return null;
            }
            return new FirmwareFileMeta(release.getFirmwarePath(), release.getType(), release.getVersion());
        }
        OtaEntity otaEntity = otaService.selectById(id);
        if (otaEntity == null) {
            return null;
        }
        return new FirmwareFileMeta(otaEntity.getFirmwarePath(), otaEntity.getType(), otaEntity.getVersion());
    }

    private Path resolveFilePath(String firmwarePath) {
        Path path = Paths.get(firmwarePath).isAbsolute()
                ? Paths.get(firmwarePath)
                : Paths.get(System.getProperty("user.dir"), firmwarePath);
        if (Files.exists(path) && Files.isRegularFile(path)) {
            return path;
        }
        String fileName = new File(firmwarePath).getName();
        Path altPath = Paths.get(System.getProperty("user.dir"), "firmware", fileName);
        if (Files.exists(altPath) && Files.isRegularFile(altPath)) {
            return altPath;
        }
        return null;
    }

    private String calculateMD5(MultipartFile file) throws IOException {
        try (var in = file.getInputStream()) {
            return DigestUtil.md5Hex(in);
        }
    }

    private record FirmwareFileMeta(String firmwarePath, String type, String version) {
    }
}
