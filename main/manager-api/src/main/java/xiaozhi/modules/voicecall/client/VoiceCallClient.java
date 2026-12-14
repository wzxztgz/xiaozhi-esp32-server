package xiaozhi.modules.voicecall.client;

import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;
import java.time.OffsetDateTime;
import java.time.format.DateTimeParseException;
import java.util.List;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import org.apache.commons.lang3.StringUtils;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.stereotype.Component;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import lombok.extern.slf4j.Slf4j;
import xiaozhi.modules.sys.service.SysParamsService;

@Slf4j
@Component
public class VoiceCallClient {

    public static final String PARAM_PREFIX = "voice_call.";
    private static final String VERSION = "1.0.0";
    private static final int DEFAULT_TIMEOUT_MS = 5000;
    private static final long RETRY_BUDGET_MS = 8000;
    private static final long[] BACKOFF_MS = { 1000, 2000 };

    private final SysParamsService sysParamsService;
    private final ObjectMapper objectMapper;
    private final HttpClient httpClient;

    @Autowired
    public VoiceCallClient(SysParamsService sysParamsService, ObjectMapper objectMapper) {
        this(sysParamsService, objectMapper, HttpClient.newBuilder().connectTimeout(Duration.ofSeconds(3)).build());
    }

    VoiceCallClient(SysParamsService sysParamsService, ObjectMapper objectMapper, HttpClient httpClient) {
        this.sysParamsService = sysParamsService;
        this.objectMapper = objectMapper;
        this.httpClient = httpClient;
    }

    public record CallResponse(String code, String message, JsonNode data) {
    }

    public boolean isEnabled() {
        return Boolean.parseBoolean(param("enabled")) && StringUtils.isNotBlank(param("base_url"));
    }

    public CallResponse createCall(String requestId, String mode, String accountId, String mac,
            String nickname, List<Map<String, String>> targets) {
        String token = param("token");
        URI uri;
        HttpRequest.BodyPublisher body;
        try {
            String baseUrl = param("base_url");
            uri = URI.create((baseUrl.endsWith("/") ? baseUrl.substring(0, baseUrl.length() - 1) : baseUrl)
                    + "/v1/voice-calls");
            if (!"https".equalsIgnoreCase(uri.getScheme()) || uri.getHost() == null || uri.getUserInfo() != null
                    || uri.getRawQuery() != null || uri.getRawFragment() != null || StringUtils.isBlank(token)) {
                return new CallResponse("CONFIG_ERROR", null, null);
            }
            body = HttpRequest.BodyPublishers.ofByteArray(objectMapper.writeValueAsBytes(Map.of(
                    "version", VERSION, "request_id", requestId, "mode", mode, "account_id", accountId,
                    "mac", mac, "nickname", nickname, "targets", targets)));
        } catch (IllegalArgumentException | JsonProcessingException e) {
            return new CallResponse("CONFIG_ERROR", null, null);
        }

        int timeoutMs = timeoutMs();
        long started = System.nanoTime();
        CallResponse result = uncertain();
        for (int attempt = 0; attempt <= BACKOFF_MS.length; attempt++) {
            long remainingMs = RETRY_BUDGET_MS - TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started);
            if (remainingMs <= 0) {
                break;
            }
            long retryAfterMs = 0;
            try {
                HttpRequest request = HttpRequest.newBuilder(uri)
                        .timeout(Duration.ofMillis(Math.min(timeoutMs, remainingMs)))
                        .header("Authorization", "Bearer " + token)
                        .header("Content-Type", "application/json")
                        .POST(body)
                        .build();
                HttpResponse<String> response = httpClient.send(request, HttpResponse.BodyHandlers.ofString());
                result = parse(response, requestId);
                if (response.statusCode() != 429 && response.statusCode() != 503
                        && !"COMMIT_UNCERTAIN".equals(result.code())) {
                    return result;
                }
                retryAfterMs = retryAfterMs(response);
            } catch (IOException e) {
                result = uncertain();
                log.warn("voice_call transport failure: requestId={} attempt={}", requestId, attempt + 1);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                return uncertain();
            } catch (IllegalArgumentException e) {
                return new CallResponse("CONFIG_ERROR", null, null);
            }

            if (attempt == BACKOFF_MS.length) {
                break;
            }
            long waitMs = Math.max(BACKOFF_MS[attempt], retryAfterMs);
            if (TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - started) + waitMs + 500 >= RETRY_BUDGET_MS) {
                break;
            }
            try {
                Thread.sleep(waitMs);
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
                break;
            }
        }
        return result;
    }

    private CallResponse parse(HttpResponse<String> response, String requestId) {
        int status = response.statusCode();
        try {
            JsonNode root = objectMapper.readTree(response.body());
            if (root != null && root.isObject() && VERSION.equals(root.path("version").asText())
                    && root.path("code").isTextual() && !root.path("code").asText().isBlank()) {
                String code = root.path("code").asText();
                if (!"OK".equals(code) && status >= 400) {
                    return new CallResponse(code, root.path("message").asText(null), root.get("data"));
                }
                if ("OK".equals(code) && status == 200 && requestId.equals(root.path("request_id").asText())
                        && validCallData(root.path("data"))) {
                    return new CallResponse(code, root.path("message").asText(null), root.get("data"));
                }
            }
        } catch (JsonProcessingException e) {
            log.warn("voice_call invalid response: requestId={} status={}", requestId, status);
        }
        return switch (status) {
            case 429 -> new CallResponse("RATE_LIMITED", null, null);
            default -> status >= 400 && status < 500
                    ? new CallResponse("SERVICE_ERROR", null, null)
                    : uncertain();
        };
    }

    private static boolean validCallData(JsonNode data) {
        if (!data.path("call_id").isTextual() || data.path("call_id").asText().isBlank()
                || !"ringing".equals(data.path("state").asText()) || !data.path("expires_at").isTextual()) {
            return false;
        }
        try {
            OffsetDateTime.parse(data.path("expires_at").asText());
            return true;
        } catch (DateTimeParseException e) {
            return false;
        }
    }

    private static long retryAfterMs(HttpResponse<?> response) {
        try {
            long seconds = Long.parseLong(response.headers().firstValue("Retry-After").orElse("0").trim());
            return Math.clamp(seconds, 0, RETRY_BUDGET_MS / 1000) * 1000;
        } catch (NumberFormatException e) {
            return 0;
        }
    }

    private static CallResponse uncertain() {
        return new CallResponse("COMMIT_UNCERTAIN", null, null);
    }

    private String param(String suffix) {
        String value = StringUtils.trimToEmpty(sysParamsService.getValue(PARAM_PREFIX + suffix, true));
        return "null".equalsIgnoreCase(value) ? "" : value;
    }

    private int timeoutMs() {
        try {
            return Math.clamp(Integer.parseInt(param("timeout_ms")), 1000, (int) RETRY_BUDGET_MS);
        } catch (NumberFormatException e) {
            return DEFAULT_TIMEOUT_MS;
        }
    }
}
