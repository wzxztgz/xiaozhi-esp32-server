package xiaozhi.modules.agent.util;

import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.commons.lang3.StringUtils;

public final class OwnerTitlePrompt {

    private static final String PLACEHOLDER = "{{owner_title}}";
    private static final String SECTION = "[主人称呼]\n请称呼用户为「" + PLACEHOLDER + "」。";
    private static final Pattern SECTION_PATTERN = Pattern.compile(
            "(?:\\R)?\\[主人称呼](?:\\s|\\\\n)*请称呼用户为(?:「([^」\\r\\n]{1,64})」|\"([^\"\\r\\n]{1,64})\"|'([^'\\r\\n]{1,64})')。?");

    private OwnerTitlePrompt() {
    }

    public static String extractLegacyTitle(String prompt) {
        Matcher matcher = SECTION_PATTERN.matcher(StringUtils.defaultString(prompt));
        while (matcher.find()) {
            String title = StringUtils.trimToNull(
                    StringUtils.firstNonBlank(matcher.group(1), matcher.group(2), matcher.group(3)));
            if (title != null && !PLACEHOLDER.equals(title)) {
                return title;
            }
        }
        return null;
    }

    public static String parameterize(String prompt, boolean addSection) {
        String current = StringUtils.defaultString(prompt);
        Matcher section = SECTION_PATTERN.matcher(current);
        if (section.find()) {
            return section.replaceAll(match -> (match.group().startsWith("[") ? "" : "\n") + SECTION);
        }
        if (!addSection) {
            return prompt;
        }
        if (current.isBlank()) {
            return SECTION;
        }
        int supplement = current.indexOf("\n[补充设定]\n");
        if (supplement >= 0) {
            return current.substring(0, supplement) + "\n" + SECTION + current.substring(supplement);
        }
        return current.stripTrailing() + "\n" + SECTION;
    }

    public static String render(String prompt, String assistantName, String ownerTitle) {
        if (prompt == null) {
            return null;
        }
        boolean hasTitle = StringUtils.isNotBlank(ownerTitle);
        String template = hasTitle ? parameterize(prompt, false) : SECTION_PATTERN.matcher(prompt).replaceAll("");
        return StringUtils.replaceEach(template,
                new String[] { "{{assistant_name}}", PLACEHOLDER },
                new String[] { StringUtils.defaultIfBlank(assistantName, "小智"), hasTitle ? ownerTitle : "用户" });
    }
}
