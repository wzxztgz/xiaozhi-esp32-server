package xiaozhi.modules.sys.service.impl;

import java.io.BufferedReader;
import java.io.IOException;
import java.io.InputStreamReader;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.InvalidPathException;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.time.LocalDate;
import java.time.LocalDateTime;
import java.time.format.DateTimeFormatter;
import java.time.format.DateTimeFormatterBuilder;
import java.time.format.DateTimeParseException;
import java.time.temporal.ChronoField;
import java.time.temporal.ChronoUnit;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.Locale;
import java.util.PriorityQueue;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
import java.util.stream.Stream;

import org.apache.commons.lang3.StringUtils;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import lombok.RequiredArgsConstructor;
import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.modules.sys.service.ServerLogService;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.vo.ServerLogPageVO;

/**
 * 扫描 xiaozhi-server 的 server.log 与按大小轮转的 server.*.log。
 * 文件名上的时间是轮转时刻，过滤以行首时间戳为准。
 */
@Service
@RequiredArgsConstructor
public class ServerLogServiceImpl implements ServerLogService {
    private static final Logger logger = LoggerFactory.getLogger(ServerLogServiceImpl.class);

    static final String PARAM_CODE = "server.log_dir";
    static final int MAX_MATCHES = 5000;
    private static final DateTimeFormatter MINUTE = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm");
    private static final long MAX_RANGE_MINUTES = 31L * 24 * 60;
    static final int MAX_LIMIT = 200;
    static final int MAX_LINE_LENGTH = 16000;
    static final int MAX_KEYWORD_LENGTH = 200;

    private static final Pattern FILE_NAME = Pattern.compile("^server(?:\\..+)?\\.log$");
    private static final Pattern TAGGED_DEVICE = Pattern.compile(" - \\[device_id=([^\\]]+)\\] ");
    private static final Pattern LEGACY_DEVICE = Pattern.compile(
            "\\bdevice_id=([a-zA-Z0-9:_.-]+)|['\"]device-id['\"]\\s*:\\s*['\"]([a-zA-Z0-9:_.-]+)['\"]");
    private static final Pattern LINE_TIME = Pattern.compile(
            "^(\\d{4}-\\d{2}-\\d{2} \\d{2}:\\d{2}:\\d{2}(?:\\.\\d{1,6})?)");
    private static final DateTimeFormatter TIMESTAMP = new DateTimeFormatterBuilder()
            .appendPattern("yyyy-MM-dd HH:mm:ss")
            .optionalStart()
            .appendFraction(ChronoField.NANO_OF_SECOND, 1, 6, true)
            .optionalEnd()
            .toFormatter();

    private final SysParamsService sysParamsService;

    @Value("${xiaozhi.server-log.dir:}")
    private String configuredDir;

    @Override
    public ServerLogPageVO query(String startDate, String endDate, String keyword, Integer page, Integer limit,
            String order, String after, String before, String deviceId) {
        LocalDateTime startTime = parseDateTime(startDate, false);
        LocalDateTime endTime = parseDateTime(endDate, true);
        LocalDateTime afterTime = parseCursor(after);
        LocalDateTime beforeTime = parseCursor(before);
        if (endTime.isBefore(startTime) || ChronoUnit.MINUTES.between(startTime, endTime) > MAX_RANGE_MINUTES) {
            throw new RenException(ErrorCode.SERVER_LOG_DATE_RANGE_INVALID);
        }
        int pageNo = page == null || page < 1 ? 1 : page;
        int pageSize = limit == null || limit < 1 ? 100 : Math.min(limit, MAX_LIMIT);
        String needle = StringUtils.trimToEmpty(keyword).toLowerCase(Locale.ROOT);
        String device = StringUtils.trimToEmpty(deviceId);
        if (needle.length() > MAX_KEYWORD_LENGTH) {
            needle = needle.substring(0, MAX_KEYWORD_LENGTH);
        }

        boolean ascending = "asc".equalsIgnoreCase(StringUtils.trimToEmpty(order));
        Path dir = resolveDir();
        // 倒序保留最新的，正序保留最早的。堆顶是即将被挤掉的那一条。
        Comparator<LogHit> chronological = Comparator.comparing(LogHit::time).thenComparingLong(LogHit::seq);
        PriorityQueue<LogHit> kept = new PriorityQueue<>(ascending ? chronological.reversed() : chronological);
        boolean truncated = false;
        long seq = 0;

        for (Path file : listLogFiles(dir)) {
            try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                    Files.newInputStream(file),
                    StandardCharsets.UTF_8.newDecoder()
                            .onMalformedInput(CodingErrorAction.REPLACE)
                            .onUnmappableCharacter(CodingErrorAction.REPLACE)))) {
                String line;
                while ((line = reader.readLine()) != null) {
                    Matcher matcher = LINE_TIME.matcher(line);
                    if (!matcher.find()) {
                        continue;
                    }
                    LocalDateTime time;
                    try {
                        time = LocalDateTime.parse(matcher.group(1), TIMESTAMP);
                    } catch (DateTimeParseException ex) {
                        continue;
                    }
                    if (time.isBefore(startTime) || time.isAfter(endTime)) {
                        continue;
                    }
                    if (afterTime != null && !time.isAfter(afterTime)) {
                        continue;
                    }
                    if (beforeTime != null && time.isAfter(beforeTime)) {
                        continue;
                    }
                    if (!needle.isEmpty() && !line.toLowerCase(Locale.ROOT).contains(needle)) {
                        continue;
                    }
                    if (!device.isEmpty() && !matchesDevice(line, device)) {
                        continue;
                    }
                    if (line.length() > MAX_LINE_LENGTH) {
                        line = line.substring(0, MAX_LINE_LENGTH);
                    }
                    LogHit hit = new LogHit(time, seq++, line);
                    if (kept.size() < MAX_MATCHES) {
                        kept.add(hit);
                    } else {
                        truncated = true;
                        LogHit edge = kept.peek();
                        boolean newer = edge != null && compareHit(hit, edge) > 0;
                        if (edge != null && (ascending ? !newer : newer)) {
                            kept.poll();
                            kept.add(hit);
                        }
                    }
                }
            } catch (IOException ex) {
                logger.warn("读取服务端日志失败: {}", file, ex);
                throw new RenException(ErrorCode.SERVER_LOG_DIR_UNREADABLE);
            }
        }

        List<LogHit> sorted = new ArrayList<>(kept);
        sorted.sort(ascending ? chronological : chronological.reversed());
        int from = (pageNo - 1) * pageSize;
        List<String> pageLines = new ArrayList<>();
        if (from < sorted.size()) {
            int to = Math.min(from + pageSize, sorted.size());
            for (LogHit hit : sorted.subList(from, to)) {
                pageLines.add(hit.line());
            }
        }

        ServerLogPageVO vo = new ServerLogPageVO();
        vo.setList(pageLines);
        vo.setTotal(sorted.size());
        vo.setTruncated(truncated);
        return vo;
    }

    private static boolean matchesDevice(String line, String device) {
        Matcher tagged = TAGGED_DEVICE.matcher(line);
        if (tagged.find()) {
            return device.equalsIgnoreCase(tagged.group(1));
        }
        Matcher legacy = LEGACY_DEVICE.matcher(line);
        return legacy.find()
                && device.equalsIgnoreCase(legacy.group(1) == null ? legacy.group(2) : legacy.group(1));
    }

    private Path resolveDir() {
        String paramDir = sysParamsService.getValue(PARAM_CODE, false);
        String raw = StringUtils.isNotBlank(paramDir) ? paramDir.trim() : StringUtils.trimToEmpty(configuredDir);
        if (StringUtils.isBlank(raw)) {
            throw new RenException(ErrorCode.SERVER_LOG_DIR_NOT_CONFIGURED);
        }
        Path dir;
        try {
            dir = Paths.get(raw).toAbsolutePath().normalize();
        } catch (InvalidPathException ex) {
            logger.warn("服务端日志目录非法: {}", raw);
            throw new RenException(ErrorCode.SERVER_LOG_DIR_UNREADABLE);
        }
        if (!Files.isDirectory(dir) || !Files.isReadable(dir)) {
            logger.warn("服务端日志目录不可读: {}", dir);
            throw new RenException(ErrorCode.SERVER_LOG_DIR_UNREADABLE);
        }
        return dir;
    }

    private List<Path> listLogFiles(Path dir) {
        Path realDir;
        try {
            realDir = dir.toRealPath();
        } catch (IOException ex) {
            logger.warn("服务端日志目录不可读: {}", dir, ex);
            throw new RenException(ErrorCode.SERVER_LOG_DIR_UNREADABLE);
        }
        try (Stream<Path> stream = Files.list(dir)) {
            List<Path> files = new ArrayList<>();
            for (Path file : stream.toList()) {
                if (!Files.isRegularFile(file)) {
                    continue;
                }
                String name = file.getFileName().toString();
                if (!FILE_NAME.matcher(name).matches()) {
                    continue;
                }
                try {
                    Path realFile = file.toRealPath();
                    if (realFile.startsWith(realDir)) {
                        files.add(realFile);
                    }
                } catch (IOException ex) {
                    logger.warn("跳过无法解析的日志文件: {}", file, ex);
                }
            }
            return files;
        } catch (IOException ex) {
            logger.warn("列出服务端日志失败: {}", dir, ex);
            throw new RenException(ErrorCode.SERVER_LOG_DIR_UNREADABLE);
        }
    }

    private int compareHit(LogHit left, LogHit right) {
        int byTime = left.time().compareTo(right.time());
        if (byTime != 0) {
            return byTime;
        }
        return Long.compare(left.seq(), right.seq());
    }

    private LocalDateTime parseCursor(String value) {
        if (StringUtils.isBlank(value)) {
            return null;
        }
        String text = value.trim();
        try {
            return LocalDateTime.parse(text, TIMESTAMP);
        } catch (DateTimeParseException ignored) {
            try {
                return LocalDateTime.parse(text, MINUTE);
            } catch (DateTimeParseException ex) {
                throw new RenException(ErrorCode.SERVER_LOG_DATE_RANGE_INVALID);
            }
        }
    }

    /**
     * 接受 yyyy-MM-dd HH:mm。结束时间含该分钟最后一秒的毫秒。也接受仅日期，按当天起止处理。
     */
    private LocalDateTime parseDateTime(String value, boolean endOfRange) {
        if (StringUtils.isBlank(value)) {
            throw new RenException(ErrorCode.SERVER_LOG_DATE_RANGE_INVALID);
        }
        String text = value.trim();
        try {
            LocalDateTime minute = LocalDateTime.parse(text, MINUTE);
            return endOfRange ? minute.withSecond(59).withNano(999_999_999) : minute.withSecond(0);
        } catch (DateTimeParseException ignored) {
            try {
                LocalDate day = LocalDate.parse(text);
                return endOfRange ? day.atTime(23, 59, 59, 999_999_999) : day.atStartOfDay();
            } catch (DateTimeParseException ex) {
                throw new RenException(ErrorCode.SERVER_LOG_DATE_RANGE_INVALID);
            }
        }
    }

    private record LogHit(LocalDateTime time, long seq, String line) {
    }
}
