package xiaozhi.modules.voicemsg.client;

import java.net.URI;
import java.net.http.HttpClient;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.UUID;
import java.util.concurrent.ConcurrentHashMap;
import java.util.regex.Pattern;

import org.apache.commons.lang3.StringUtils;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.http.HttpEntity;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.http.client.BufferingClientHttpRequestFactory;
import org.springframework.http.client.JdkClientHttpRequestFactory;
import org.springframework.stereotype.Component;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestClientResponseException;
import org.springframework.web.client.RestTemplate;
import org.springframework.web.util.UriComponentsBuilder;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import lombok.extern.slf4j.Slf4j;
import xiaozhi.common.exception.RenException;
import xiaozhi.modules.sys.service.SysParamsService;

/**
 * 留言业务服务 HTTP 客户端。
 * 统一封装鉴权、参数规范化、超时控制、自动重试与幂等保护及敏感凭据脱敏。
 */
@Slf4j
@Component
public class VoiceMsgClient {

    public static final String PARAM_ENABLED = "voice_message.enabled";
    public static final String PARAM_BASE_URL = "voice_message.base_url";
    public static final String PARAM_TOKEN = "voice_message.token";
    public static final String PARAM_TIMEOUT_MS = "voice_message.timeout_ms";

    public static final String API_VERSION = "1.0.0";
    private static final int DEFAULT_TIMEOUT_MS = 5000;
    private static final int CONNECT_TIMEOUT_MS = 3000;
    private static final long TOTAL_RETRY_BUDGET_MS = 8000L;
    private static final long[] RETRY_BACKOFF_MS = { 1000L, 2000L };

    private static final Pattern MAC_HEX_COLON = Pattern.compile("^([0-9A-F]{2}:){5}[0-9A-F]{2}$");
    private static final Pattern SAFE_REQUEST_ID = Pattern.compile("^[A-Za-z0-9._-]{1,80}$");
    private static final Pattern CONTROL_CHARS = Pattern.compile("\\p{Cntrl}+");

    private static final Set<String> RETRYABLE_CODES = Set.of(
            "RATE_LIMITED",
            "SERVICE_UNAVAILABLE",
            "REQUEST_IN_PROGRESS",
            "COMMIT_UNCERTAIN");

    @FunctionalInterface
    public interface HttpExecutor {
        RawHttpResponse execute(HttpMethod method, URI uri, HttpHeaders headers, Object body, int timeoutMs);
    }

    @FunctionalInterface
    public interface Sleeper {
        void sleep(long millis) throws InterruptedException;
    }

    public record RawHttpResponse(int statusCode, HttpHeaders headers, String body) {
    }

    public record VoiceMsgConfig(boolean enabled, String baseUrl, String token, int timeoutMs) {
    }

    public record VoiceMsgApiResponse(
            int httpStatus,
            String requestId,
            String code,
            String message,
            JsonNode data,
            boolean idempotentReplayed,
            boolean uncertain) {

        public boolean isOk() {
            return httpStatus == 200 && "OK".equals(code) && !uncertain;
        }
    }

    private final SysParamsService sysParamsService;
    private final ObjectMapper objectMapper;
    private final HttpExecutor httpExecutor;
    private final Sleeper sleeper;
    private final Map<Integer, RestTemplate> restTemplateCache = new ConcurrentHashMap<>();

    @Autowired
    public VoiceMsgClient(SysParamsService sysParamsService, ObjectMapper objectMapper) {
        this.sysParamsService = sysParamsService;
        this.objectMapper = objectMapper;
        this.httpExecutor = this::executeWithRestTemplate;
        this.sleeper = Thread::sleep;
    }

    public VoiceMsgClient(SysParamsService sysParamsService, ObjectMapper objectMapper,
            HttpExecutor httpExecutor, Sleeper sleeper) {
        this.sysParamsService = sysParamsService;
        this.objectMapper = objectMapper;
        this.httpExecutor = httpExecutor;
        this.sleeper = sleeper;
    }

    public VoiceMsgConfig loadConfig() {
        String enabledRaw = cleanParam(sysParamsService.getValue(PARAM_ENABLED, true));
        boolean enabled = StringUtils.isBlank(enabledRaw) || Boolean.parseBoolean(enabledRaw);
        String baseUrl = StringUtils.removeEnd(cleanParam(sysParamsService.getValue(PARAM_BASE_URL, true)), "/");
        String token = cleanParam(sysParamsService.getValue(PARAM_TOKEN, true));
        int timeoutMs = parseTimeoutMs(cleanParam(sysParamsService.getValue(PARAM_TIMEOUT_MS, true)));
        return new VoiceMsgConfig(enabled, baseUrl, token, timeoutMs);
    }

    public boolean isEnabledAndConfigured() {
        VoiceMsgConfig cfg = loadConfig();
        return cfg.enabled() && StringUtils.isNotBlank(cfg.baseUrl());
    }

    public VoiceMsgConfig requireConfigured() {
        VoiceMsgConfig cfg = loadConfig();
        if (!cfg.enabled() || StringUtils.isBlank(cfg.baseUrl())) {
            throw new RenException("留言服务暂未开启或未配置地址");
        }
        if (StringUtils.isBlank(cfg.token())) {
            throw new RenException("留言服务后台凭据未配置");
        }
        return cfg;
    }

    /**
     * 3.1 建立好友关系 POST /v1/friendships/add
     */
    public VoiceMsgApiResponse addFriendship(
            String requestId,
            String accountId,
            String peerAccountId,
            String peerNicknameAtCreation) {
        VoiceMsgConfig cfg = requireConfigured();
        String reqId = normalizeOrGenerateRequestId(requestId, "friend-add");
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("version", API_VERSION);
        body.put("request_id", reqId);
        body.put("account_id", requireValidAccountId(accountId));
        body.put("peer_account_id", requireValidAccountId(peerAccountId));
        body.put("peer_nickname_at_friendship_creation", requireValidNickname(peerNicknameAtCreation));

        URI uri = URI.create(cfg.baseUrl() + "/v1/friendships/add");
        return callWithRetry(cfg, HttpMethod.POST, uri, reqId, body);
    }

    /**
     * 3.2 删除好友关系 / 清理解绑设备 POST /v1/friendships/remove
     */
    public VoiceMsgApiResponse removeFriendship(
            String requestId,
            String accountId,
            String peerAccountId,
            String unbindMac) {
        VoiceMsgConfig cfg = requireConfigured();
        String reqId = normalizeOrGenerateRequestId(requestId, "friend-rm");
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("version", API_VERSION);
        body.put("request_id", reqId);
        body.put("account_id", requireValidAccountId(accountId));
        if (StringUtils.isNotBlank(peerAccountId)) {
            body.put("peer_account_id", requireValidAccountId(peerAccountId));
        }
        if (StringUtils.isNotBlank(unbindMac)) {
            body.put("unbind_mac", requireNormalizedMac(unbindMac));
        }
        URI uri = URI.create(cfg.baseUrl() + "/v1/friendships/remove");
        return callWithRetry(cfg, HttpMethod.POST, uri, reqId, body);
    }

    /**
     * 3.3 查询好友列表 GET /v1/friendships
     */
    public VoiceMsgApiResponse listFriendships(String requestId, String accountId) {
        VoiceMsgConfig cfg = requireConfigured();
        String reqId = normalizeOrGenerateRequestId(requestId, "friend-list");
        URI uri = UriComponentsBuilder.fromUriString(cfg.baseUrl() + "/v1/friendships")
                .queryParam("account_id", requireValidAccountId(accountId))
                .queryParam("version", API_VERSION)
                .build()
                .encode()
                .toUri();
        return callWithRetry(cfg, HttpMethod.GET, uri, reqId, null);
    }

    /**
     * 4.1 申请发送留言 POST /v1/message-batches
     */
    public VoiceMsgApiResponse createMessageBatch(
            String requestId,
            String senderAccountId,
            String senderMac,
            String senderNickname,
            List<Map<String, String>> targets) {
        VoiceMsgConfig cfg = requireConfigured();
        String reqId = normalizeOrGenerateRequestId(requestId, "msg-batch");
        Map<String, Object> body = new LinkedHashMap<>();
        body.put("version", API_VERSION);
        body.put("request_id", reqId);
        body.put("sender_account_id", requireValidAccountId(senderAccountId));
        body.put("sender_mac", requireNormalizedMac(senderMac));
        body.put("sender_nickname", requireValidNickname(senderNickname));
        body.put("targets", targets);

        URI uri = URI.create(cfg.baseUrl() + "/v1/message-batches");
        return callWithRetry(cfg, HttpMethod.POST, uri, reqId, body);
    }

    private VoiceMsgApiResponse callWithRetry(
            VoiceMsgConfig cfg,
            HttpMethod method,
            URI uri,
            String requestId,
            Map<String, Object> body) {
        long startNano = System.nanoTime();
        HttpHeaders headers = buildHeaders(cfg.token(), method, requestId);
        String requestParams = describeRequest(method, uri, body);

        VoiceMsgApiResponse lastResponse = null;
        for (int attempt = 0; attempt <= RETRY_BACKOFF_MS.length; attempt++) {
            long retryAfterMs = 0L;
            try {
                RawHttpResponse raw = httpExecutor.execute(method, uri, headers, body, cfg.timeoutMs());
                lastResponse = parseResponse(raw, requestId, requestParams);
                if (!shouldRetry(lastResponse)) {
                    logFailure(lastResponse, requestParams, false);
                    return lastResponse;
                }
                log.warn("voice_msg api retryable: attempt={} {} http={} code={} message={}",
                        attempt + 1, requestParams, lastResponse.httpStatus(), lastResponse.code(),
                        lastResponse.message());
                retryAfterMs = parseRetryAfterMs(raw.headers());
            } catch (ResourceAccessException e) {
                log.error("voice_msg network/timeout attempt={}: {} err={}",
                        attempt + 1, requestParams, e.getMessage(), e);
                lastResponse = new VoiceMsgApiResponse(
                        503, requestId, "COMMIT_UNCERTAIN", "现在还确认不了结果。", null, false, true);
            } catch (Exception e) {
                log.error("voice_msg unexpected error attempt={}: {} err={}",
                        attempt + 1, requestParams, e.getMessage(), e);
                lastResponse = new VoiceMsgApiResponse(
                        503, requestId, "COMMIT_UNCERTAIN", "现在还确认不了结果。", null, false, true);
            }

            if (attempt >= RETRY_BACKOFF_MS.length) {
                break;
            }
            long waitMs = Math.max(RETRY_BACKOFF_MS[attempt], retryAfterMs);
            long elapsedMs = (System.nanoTime() - startNano) / 1_000_000L;
            if (elapsedMs + waitMs + 500L > TOTAL_RETRY_BUDGET_MS) {
                break;
            }
            try {
                sleeper.sleep(waitMs);
            } catch (InterruptedException ie) {
                Thread.currentThread().interrupt();
                break;
            }
        }
        logFailure(lastResponse, requestParams, true);
        return lastResponse;
    }

    private static void logFailure(VoiceMsgApiResponse response, String requestParams, boolean afterRetry) {
        if (response == null || response.isOk()) {
            return;
        }
        String stage = afterRetry ? "failed after retry" : "rejected";
        if (response.httpStatus() >= 400 || response.uncertain()) {
            log.error("voice_msg api {}: {} http={} code={} message={}",
                    stage, requestParams, response.httpStatus(), response.code(), response.message());
            return;
        }
        log.warn("voice_msg api {}: {} http={} code={} message={}",
                stage, requestParams, response.httpStatus(), response.code(), response.message());
    }

    private String describeRequest(HttpMethod method, URI uri, Map<String, Object> body) {
        String bodyText = "";
        if (body != null && !body.isEmpty()) {
            try {
                bodyText = objectMapper.writeValueAsString(body);
            } catch (Exception e) {
                bodyText = String.valueOf(body);
            }
            if (bodyText.length() > 2000) {
                bodyText = bodyText.substring(0, 2000) + "...";
            }
        }
        return "method=" + method + " uri=" + uri + (bodyText.isEmpty() ? "" : " body=" + bodyText);
    }

    private VoiceMsgApiResponse parseResponse(RawHttpResponse raw, String requestId, String requestParams) {
        boolean replayed = raw.headers() != null
                && "true".equalsIgnoreCase(raw.headers().getFirst("Idempotent-Replayed"));
        String payload = raw.body();
        if (StringUtils.isBlank(payload)) {
            log.error("voice_msg empty body: status={} reqId={} {}", raw.statusCode(), requestId, requestParams);
            return new VoiceMsgApiResponse(
                    raw.statusCode(), requestId, "COMMIT_UNCERTAIN", "现在还确认不了结果。", null, replayed, true);
        }
        try {
            JsonNode root = objectMapper.readTree(payload);
            if (!root.isObject() || !root.has("code")) {
                log.error("voice_msg non-contract json: status={} reqId={} {} resp={}",
                        raw.statusCode(), requestId, requestParams, abbreviate(payload));
                return new VoiceMsgApiResponse(
                        raw.statusCode(), requestId, "COMMIT_UNCERTAIN", "现在还确认不了结果。", null, replayed, true);
            }
            String respReqId = textOrDefault(root, "request_id", requestId);
            String code = textOrDefault(root, "code", "INTERNAL");
            String message = textOrDefault(root, "message", "");
            JsonNode data = root.has("data") && !root.get("data").isNull() ? root.get("data") : null;
            boolean uncertain = "COMMIT_UNCERTAIN".equals(code);
            return new VoiceMsgApiResponse(raw.statusCode(), respReqId, code, message, data, replayed, uncertain);
        } catch (Exception e) {
            log.error("voice_msg invalid json response: status={} reqId={} {} resp={}",
                    raw.statusCode(), requestId, requestParams, abbreviate(payload));
            return new VoiceMsgApiResponse(
                    raw.statusCode(), requestId, "COMMIT_UNCERTAIN", "现在还确认不了结果。", null, replayed, true);
        }
    }

    private static boolean shouldRetry(VoiceMsgApiResponse resp) {
        if (resp == null) {
            return true;
        }
        return resp.uncertain() || RETRYABLE_CODES.contains(resp.code());
    }

    private static long parseRetryAfterMs(HttpHeaders headers) {
        if (headers == null) {
            return 0L;
        }
        String val = headers.getFirst("Retry-After");
        if (StringUtils.isBlank(val)) {
            return 0L;
        }
        try {
            long sec = Long.parseLong(val.trim());
            return sec > 0 ? sec * 1000L : 0L;
        } catch (NumberFormatException e) {
            return 0L;
        }
    }

    private static HttpHeaders buildHeaders(String token, HttpMethod method, String requestId) {
        HttpHeaders headers = new HttpHeaders();
        headers.setBearerAuth(token);
        if (method == HttpMethod.POST) {
            headers.setContentType(MediaType.APPLICATION_JSON);
        } else {
            headers.set("X-Request-ID", requestId);
        }
        return headers;
    }

    private RawHttpResponse executeWithRestTemplate(
            HttpMethod method,
            URI uri,
            HttpHeaders headers,
            Object body,
            int timeoutMs) {
        RestTemplate client = restTemplateCache.computeIfAbsent(timeoutMs, this::createRestTemplate);
        try {
            ResponseEntity<String> entity = client.exchange(
                    uri,
                    method,
                    new HttpEntity<>(body, headers),
                    String.class);
            return new RawHttpResponse(entity.getStatusCode().value(), entity.getHeaders(), entity.getBody());
        } catch (RestClientResponseException e) {
            return new RawHttpResponse(
                    e.getStatusCode().value(),
                    e.getResponseHeaders(),
                    e.getResponseBodyAsString());
        }
    }

    private RestTemplate createRestTemplate(int readTimeoutMs) {
        HttpClient httpClient = HttpClient.newBuilder()
                .connectTimeout(Duration.ofMillis(CONNECT_TIMEOUT_MS))
                .build();
        JdkClientHttpRequestFactory factory = new JdkClientHttpRequestFactory(httpClient);
        factory.setReadTimeout(Duration.ofMillis(readTimeoutMs));
        return new RestTemplate(new BufferingClientHttpRequestFactory(factory));
    }

    public static String normalizeMac(String macAddress) {
        if (StringUtils.isBlank(macAddress)) {
            return null;
        }
        String normalized = macAddress.trim().replace('-', ':').toUpperCase(Locale.ROOT);
        return MAC_HEX_COLON.matcher(normalized).matches() ? normalized : null;
    }

    public static String requireNormalizedMac(String macAddress) {
        String normalized = normalizeMac(macAddress);
        if (normalized == null) {
            throw new RenException("设备MAC地址格式不合法");
        }
        return normalized;
    }

    public static String requireValidAccountId(String accountId) {
        if (StringUtils.isBlank(accountId)) {
            throw new RenException("账号标识不能为空");
        }
        String value = accountId;
        if (CONTROL_CHARS.matcher(value).find()) {
            throw new RenException("账号标识包含非法字符");
        }
        int byteLen = value.getBytes(StandardCharsets.UTF_8).length;
        if (byteLen < 1 || byteLen > 80) {
            throw new RenException("账号标识长度超出限制");
        }
        return value;
    }

    /**
     * 规范化昵称（剔除控制字符并限制在 1~24 个 Unicode 码点），为空时回退为基于 MAC 的尾号称呼。
     */
    public static String normalizeNicknameOrFallback(String nickname, String fallbackMac) {
        String cleaned = nickname == null ? "" : CONTROL_CHARS.matcher(nickname).replaceAll("").trim();
        if (cleaned.isEmpty()) {
            cleaned = formatMacFallbackNickname(fallbackMac);
        }
        return truncateCodePoints(cleaned, 24);
    }

    public static String requireValidNickname(String nickname) {
        String cleaned = nickname == null ? "" : CONTROL_CHARS.matcher(nickname).replaceAll("").trim();
        if (cleaned.isEmpty()) {
            throw new RenException("昵称不能为空");
        }
        return truncateCodePoints(cleaned, 24);
    }

    public static String formatMacFallbackNickname(String macAddress) {
        String normalized = normalizeMac(macAddress);
        if (normalized != null && normalized.length() >= 2) {
            String lastTwo = normalized.substring(normalized.length() - 2).toLowerCase(Locale.ROOT);
            return "尾号为" + lastTwo + "的设备";
        }
        if (StringUtils.isNotBlank(macAddress)) {
            String trimmed = macAddress.trim();
            if (trimmed.length() >= 2) {
                return "尾号为" + trimmed.substring(trimmed.length() - 2).toLowerCase(Locale.ROOT) + "的设备";
            }
        }
        return "新设备";
    }

    public static String normalizeOrGenerateRequestId(String requestId, String prefix) {
        if (StringUtils.isNotBlank(requestId)) {
            String trimmed = requestId.trim();
            if (SAFE_REQUEST_ID.matcher(trimmed).matches()) {
                return trimmed;
            }
        }
        String safePrefix = StringUtils.defaultIfBlank(prefix, "req");
        String uuid = UUID.randomUUID().toString().replace("-", "");
        String generated = safePrefix + "-" + uuid;
        return generated.length() > 80 ? generated.substring(0, 80) : generated;
    }

    private static String truncateCodePoints(String text, int maxCodePoints) {
        int count = text.codePointCount(0, text.length());
        if (count <= maxCodePoints) {
            return text;
        }
        int endIndex = text.offsetByCodePoints(0, maxCodePoints);
        return text.substring(0, endIndex).trim();
    }

    private static String cleanParam(String raw) {
        if (raw == null) {
            return "";
        }
        String trimmed = raw.trim();
        return "null".equalsIgnoreCase(trimmed) ? "" : trimmed;
    }

    private static int parseTimeoutMs(String raw) {
        if (StringUtils.isBlank(raw)) {
            return DEFAULT_TIMEOUT_MS;
        }
        try {
            int val = (int) Double.parseDouble(raw);
            if (val < 1000) {
                return 1000;
            }
            return Math.min(val, 15000);
        } catch (NumberFormatException e) {
            return DEFAULT_TIMEOUT_MS;
        }
    }

    private static String abbreviate(String text) {
        if (text == null) {
            return "";
        }
        String compact = text.replaceAll("\\s+", " ").trim();
        return compact.length() > 500 ? compact.substring(0, 500) + "..." : compact;
    }

    private static String textOrDefault(JsonNode node, String field, String defaultValue) {
        if (node == null || !node.has(field) || node.get(field).isNull()) {
            return defaultValue;
        }
        return node.get(field).asText(defaultValue);
    }
}
