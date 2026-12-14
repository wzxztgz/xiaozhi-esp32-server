package xiaozhi.common.utils;

import java.util.LinkedHashSet;
import java.util.Set;

import org.apache.commons.lang3.StringUtils;

import xiaozhi.common.exception.RenException;

public final class ExcludedAccounts {
    private ExcludedAccounts() {
    }

    public static String normalize(String value) {
        Set<String> ids = new LinkedHashSet<>();
        for (String entry : StringUtils.split(StringUtils.defaultString(value), ',')) {
            String id = entry.trim();
            if (id.isEmpty()) {
                continue;
            }
            if (!id.matches("[1-9][0-9]{0,18}")) {
                throw new RenException("排除名单包含无效的账号 ID");
            }
            try {
                Long.parseLong(id);
            } catch (NumberFormatException e) {
                throw new RenException("排除名单包含无效的账号 ID");
            }
            ids.add(id);
        }
        String normalized = String.join(",", ids);
        if (normalized.length() > 2000) {
            throw new RenException("排除名单最多 2000 字符");
        }
        return normalized;
    }

    public static boolean contains(String value, Long userId) {
        return userId != null && value != null && ("," + value + ",").contains("," + userId + ",");
    }
}
