package xiaozhi.modules.device.utils;

import java.math.BigInteger;
import java.util.regex.Pattern;

import org.apache.commons.lang3.StringUtils;

/**
 * OTA 版本号安全解析与比较工具。
 * 遇到非纯数字分段时按无法比较/无法升级处理，避免抛出 NumberFormatException 影响整次 OTA 响应。
 */
public final class OtaVersionUtils {

    private static final Pattern DIGITS = Pattern.compile("^\\d+$");

    private OtaVersionUtils() {
    }

    public static boolean isValidNumericVersion(String version) {
        return parseSegments(version) != null;
    }

    /**
     * 当且仅当 candidate 和 current 均为纯数字点分版本号且 candidate > current 时返回 true。
     */
    public static boolean isHigherVersion(String candidate, String current) {
        Integer cmp = compareNumericVersions(candidate, current);
        return cmp != null && cmp > 0;
    }

    /**
     * 当且仅当 current 和 target 均为纯数字点分版本号且 current >= target 时返回 true。
     */
    public static boolean isAtLeastVersion(String current, String target) {
        Integer cmp = compareNumericVersions(current, target);
        return cmp != null && cmp >= 0;
    }

    /**
     * 当且仅当 current 与 target 均为合法纯数字点分版本号且完全相等时返回 true。
     * 用于判断设备是否已升级到某一发布单的目标版本（避免更高版本号被误判为已达标）。
     */
    public static boolean isSameVersion(String current, String target) {
        Integer cmp = compareNumericVersions(current, target);
        return cmp != null && cmp == 0;
    }

    /**
     * 比较两个纯数字点分版本号。任一格式不合法时返回 null。
     */
    public static Integer compareNumericVersions(String v1, String v2) {
        BigInteger[] parts1 = parseSegments(v1);
        BigInteger[] parts2 = parseSegments(v2);
        if (parts1 == null || parts2 == null) {
            return null;
        }
        int len = Math.max(parts1.length, parts2.length);
        for (int i = 0; i < len; i++) {
            BigInteger n1 = i < parts1.length ? parts1[i] : BigInteger.ZERO;
            BigInteger n2 = i < parts2.length ? parts2[i] : BigInteger.ZERO;
            int cmp = n1.compareTo(n2);
            if (cmp != 0) {
                return cmp > 0 ? 1 : -1;
            }
        }
        return 0;
    }

    private static BigInteger[] parseSegments(String version) {
        if (StringUtils.isBlank(version)) {
            return null;
        }
        String trimmed = version.trim();
        String[] raw = trimmed.split("\\.", -1);
        if (raw.length == 0) {
            return null;
        }
        BigInteger[] parsed = new BigInteger[raw.length];
        for (int i = 0; i < raw.length; i++) {
            if (!DIGITS.matcher(raw[i]).matches()) {
                return null;
            }
            parsed[i] = new BigInteger(raw[i]);
        }
        return parsed;
    }
}
