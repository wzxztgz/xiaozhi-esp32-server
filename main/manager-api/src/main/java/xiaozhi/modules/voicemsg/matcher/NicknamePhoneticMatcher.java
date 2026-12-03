package xiaozhi.modules.voicemsg.matcher;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Collections;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Optional;
import java.util.Set;
import java.util.regex.Pattern;

import org.apache.commons.lang3.StringUtils;
import org.springframework.stereotype.Component;

import net.sourceforge.pinyin4j.PinyinHelper;
import net.sourceforge.pinyin4j.format.HanyuPinyinCaseType;
import net.sourceforge.pinyin4j.format.HanyuPinyinOutputFormat;
import net.sourceforge.pinyin4j.format.HanyuPinyinToneType;
import net.sourceforge.pinyin4j.format.HanyuPinyinVCharType;
import net.sourceforge.pinyin4j.format.exception.BadHanyuPinyinOutputFormatCombination;

/**
 * 好友昵称同音/近音模糊匹配器。
 * 同时比对加好友时的初始昵称快照与当前用户名下智能体的最新 owner_title。
 */
@Component
public class NicknamePhoneticMatcher {

    public static final double SCORE_EXACT_TEXT = 1.00;
    public static final double SCORE_EXACT_PINYIN = 0.95;
    public static final double SCORE_FUZZY_PINYIN = 0.90;
    public static final double SCORE_CONTAINS_TEXT = 0.84;
    public static final double MIN_MATCH_SCORE = 0.75;

    private static final Pattern STRIP_CHARS = Pattern.compile("[\\s\\p{Punct}\\p{IsPunctuation}\\p{Cntrl}]+");
    private static final int MAX_READINGS_PER_CHAR = 4;

    private final HanyuPinyinOutputFormat pinyinFormat;

    public NicknamePhoneticMatcher() {
        this.pinyinFormat = new HanyuPinyinOutputFormat();
        this.pinyinFormat.setCaseType(HanyuPinyinCaseType.LOWERCASE);
        this.pinyinFormat.setToneType(HanyuPinyinToneType.WITHOUT_TONE);
        this.pinyinFormat.setVCharType(HanyuPinyinVCharType.WITH_V);
    }

    public record FriendCandidate(
            String accountId,
            String initialNickname,
            List<String> latestNicknames) {
    }

    public record MatchResult(
            String accountId,
            String matchedNickname,
            String displayNickname,
            double score) {
    }

    /**
     * 在候选好友池中查找与口述昵称最匹配的好友。
     */
    public Optional<MatchResult> matchBest(String queryNickname, Collection<FriendCandidate> candidates) {
        String normalizedQuery = normalizeText(queryNickname);
        if (normalizedQuery.isEmpty() || candidates == null || candidates.isEmpty()) {
            return Optional.empty();
        }

        List<Set<String>> querySyllables = toSyllableTokens(normalizedQuery);
        List<Set<String>> queryFuzzySyllables = toFuzzyTokens(querySyllables);
        String queryPrimaryFuzzy = joinPrimaryTokens(queryFuzzySyllables);

        MatchResult best = null;
        boolean bestFromLatest = false;

        for (FriendCandidate candidate : candidates) {
            if (candidate == null || StringUtils.isBlank(candidate.accountId())) {
                continue;
            }
            List<NamedSource> names = collectCandidateNames(candidate);
            if (names.isEmpty()) {
                continue;
            }

            String fallbackDisplay = chooseDefaultDisplayName(candidate);
            for (NamedSource source : names) {
                double score = scoreSingle(
                        normalizedQuery,
                        querySyllables,
                        queryFuzzySyllables,
                        queryPrimaryFuzzy,
                        source.normalizedText());
                if (score < MIN_MATCH_SCORE) {
                    continue;
                }
                if (best == null
                        || score > best.score() + 1e-6
                        || (Math.abs(score - best.score()) <= 1e-6 && source.latest() && !bestFromLatest)) {
                    String display = StringUtils.isNotBlank(source.rawText())
                            ? source.rawText().trim()
                            : fallbackDisplay;
                    best = new MatchResult(candidate.accountId(), source.rawText(), display, score);
                    bestFromLatest = source.latest();
                }
            }
        }

        return Optional.ofNullable(best);
    }

    /**
     * 计算两段称呼文本的匹配得分（0.0 ~ 1.0）。
     */
    public double calculateScore(String queryNickname, String candidateNickname) {
        String normalizedQuery = normalizeText(queryNickname);
        String normalizedCandidate = normalizeText(candidateNickname);
        if (normalizedQuery.isEmpty() || normalizedCandidate.isEmpty()) {
            return 0.0;
        }
        List<Set<String>> querySyllables = toSyllableTokens(normalizedQuery);
        List<Set<String>> queryFuzzy = toFuzzyTokens(querySyllables);
        return scoreSingle(
                normalizedQuery,
                querySyllables,
                queryFuzzy,
                joinPrimaryTokens(queryFuzzy),
                normalizedCandidate);
    }

    private double scoreSingle(
            String normalizedQuery,
            List<Set<String>> querySyllables,
            List<Set<String>> queryFuzzySyllables,
            String queryPrimaryFuzzy,
            String normalizedCandidate) {
        if (normalizedQuery.equals(normalizedCandidate)) {
            return SCORE_EXACT_TEXT;
        }

        List<Set<String>> candidateSyllables = toSyllableTokens(normalizedCandidate);
        if (!querySyllables.isEmpty() && tokensMatchAll(querySyllables, candidateSyllables)) {
            return SCORE_EXACT_PINYIN;
        }

        List<Set<String>> candidateFuzzy = toFuzzyTokens(candidateSyllables);
        if (!queryFuzzySyllables.isEmpty() && tokensMatchAll(queryFuzzySyllables, candidateFuzzy)) {
            return SCORE_FUZZY_PINYIN;
        }

        double bestPartial = 0.0;
        int minCodePoints = Math.min(
                normalizedQuery.codePointCount(0, normalizedQuery.length()),
                normalizedCandidate.codePointCount(0, normalizedCandidate.length()));
        if (minCodePoints >= 2
                && (normalizedCandidate.contains(normalizedQuery) || normalizedQuery.contains(normalizedCandidate))) {
            bestPartial = SCORE_CONTAINS_TEXT;
        }

        // 多音节称呼支持轻微识别偏差（如多音字或尾字微偏）；单字称呼不做编辑距离兜底以防误投
        if (queryFuzzySyllables.size() >= 2 && candidateFuzzy.size() >= 2) {
            double tokenSim = tokenSequenceSimilarity(queryFuzzySyllables, candidateFuzzy);
            String candidatePrimaryFuzzy = joinPrimaryTokens(candidateFuzzy);
            double charSim = stringSimilarity(queryPrimaryFuzzy, candidatePrimaryFuzzy);
            double combined = Math.max(tokenSim * 0.88, charSim * 0.86);
            if (combined >= MIN_MATCH_SCORE) {
                bestPartial = Math.max(bestPartial, Math.min(0.88, combined));
            }
        }

        return bestPartial;
    }

    private record NamedSource(String rawText, String normalizedText, boolean latest) {
    }

    private List<NamedSource> collectCandidateNames(FriendCandidate candidate) {
        List<NamedSource> list = new ArrayList<>();
        Set<String> seen = new LinkedHashSet<>();
        if (candidate.latestNicknames() != null) {
            for (String latest : candidate.latestNicknames()) {
                String norm = normalizeText(latest);
                if (!norm.isEmpty() && seen.add("L:" + norm)) {
                    list.add(new NamedSource(latest.trim(), norm, true));
                }
            }
        }
        String initNorm = normalizeText(candidate.initialNickname());
        if (!initNorm.isEmpty() && seen.add("I:" + initNorm)) {
            list.add(new NamedSource(candidate.initialNickname().trim(), initNorm, false));
        }
        return list;
    }

    private static String chooseDefaultDisplayName(FriendCandidate candidate) {
        if (candidate.latestNicknames() != null) {
            for (String name : candidate.latestNicknames()) {
                if (StringUtils.isNotBlank(name)) {
                    return name.trim();
                }
            }
        }
        if (StringUtils.isNotBlank(candidate.initialNickname())) {
            return candidate.initialNickname().trim();
        }
        return "好友";
    }

    static String normalizeText(String input) {
        if (StringUtils.isBlank(input)) {
            return "";
        }
        String cleaned = STRIP_CHARS.matcher(input.trim()).replaceAll("");
        return cleaned.toLowerCase(Locale.ROOT);
    }

    private List<Set<String>> toSyllableTokens(String normalized) {
        if (normalized.isEmpty()) {
            return Collections.emptyList();
        }
        List<Set<String>> tokens = new ArrayList<>();
        StringBuilder asciiBuffer = new StringBuilder();

        for (int i = 0; i < normalized.length();) {
            int cp = normalized.codePointAt(i);
            i += Character.charCount(cp);

            if (isAsciiAlphaNumeric(cp)) {
                asciiBuffer.appendCodePoint(cp);
                continue;
            }
            if (asciiBuffer.length() > 0) {
                tokens.add(Set.of(asciiBuffer.toString()));
                asciiBuffer.setLength(0);
            }

            if (cp <= 0xFFFF) {
                char ch = (char) cp;
                Set<String> readings = pinyinReadings(ch);
                if (!readings.isEmpty()) {
                    tokens.add(readings);
                    continue;
                }
            }
            tokens.add(Set.of(new String(Character.toChars(cp))));
        }

        if (asciiBuffer.length() > 0) {
            tokens.add(Set.of(asciiBuffer.toString()));
        }
        return tokens;
    }

    private Set<String> pinyinReadings(char ch) {
        try {
            String[] arr = PinyinHelper.toHanyuPinyinStringArray(ch, pinyinFormat);
            if (arr == null || arr.length == 0) {
                return Collections.emptySet();
            }
            Set<String> set = new LinkedHashSet<>();
            for (String item : arr) {
                if (StringUtils.isNotBlank(item)) {
                    set.add(item.trim());
                    if (set.size() >= MAX_READINGS_PER_CHAR) {
                        break;
                    }
                }
            }
            return set;
        } catch (BadHanyuPinyinOutputFormatCombination e) {
            return Collections.emptySet();
        }
    }

    private static List<Set<String>> toFuzzyTokens(List<Set<String>> tokens) {
        if (tokens.isEmpty()) {
            return Collections.emptyList();
        }
        List<Set<String>> result = new ArrayList<>(tokens.size());
        for (Set<String> tokenSet : tokens) {
            Set<String> fuzzySet = new LinkedHashSet<>();
            for (String s : tokenSet) {
                fuzzySet.add(normalizeFuzzySyllable(s));
            }
            result.add(fuzzySet);
        }
        return result;
    }

    /**
     * 归一常见普通话模糊音：平翘舌(zh/ch/sh->z/c/s)、鼻边音(l->n)、唇齿与舌根(f->h 仅限 hu/fu)、前后鼻音(ang/eng/ing->an/en/in)。
     */
    static String normalizeFuzzySyllable(String syllable) {
        if (StringUtils.isBlank(syllable)) {
            return "";
        }
        String s = syllable.toLowerCase(Locale.ROOT);
        if (s.startsWith("zh")) {
            s = "z" + s.substring(2);
        } else if (s.startsWith("ch")) {
            s = "c" + s.substring(2);
        } else if (s.startsWith("sh")) {
            s = "s" + s.substring(2);
        } else if (s.startsWith("l")) {
            s = "n" + s.substring(1);
        } else if (s.startsWith("fu")) {
            s = "hu" + s.substring(2);
        }

        if (s.endsWith("iang")) {
            s = s.substring(0, s.length() - 4) + "ian";
        } else if (s.endsWith("uang")) {
            s = s.substring(0, s.length() - 4) + "uan";
        } else if (s.endsWith("ang")) {
            s = s.substring(0, s.length() - 3) + "an";
        } else if (s.endsWith("eng")) {
            s = s.substring(0, s.length() - 3) + "en";
        } else if (s.endsWith("ing")) {
            s = s.substring(0, s.length() - 3) + "in";
        }
        return s;
    }

    private static boolean tokensMatchAll(List<Set<String>> a, List<Set<String>> b) {
        if (a.size() != b.size() || a.isEmpty()) {
            return false;
        }
        for (int i = 0; i < a.size(); i++) {
            if (!intersects(a.get(i), b.get(i))) {
                return false;
            }
        }
        return true;
    }

    private static boolean intersects(Set<String> left, Set<String> right) {
        for (String item : left) {
            if (right.contains(item)) {
                return true;
            }
        }
        return false;
    }

    private static String joinPrimaryTokens(List<Set<String>> tokens) {
        if (tokens.isEmpty()) {
            return "";
        }
        StringBuilder sb = new StringBuilder();
        for (Set<String> set : tokens) {
            if (!set.isEmpty()) {
                sb.append(set.iterator().next());
            }
        }
        return sb.toString();
    }

    private static double tokenSequenceSimilarity(List<Set<String>> a, List<Set<String>> b) {
        int m = a.size();
        int n = b.size();
        int[][] dp = new int[m + 1][n + 1];
        for (int i = 0; i <= m; i++) {
            dp[i][0] = i;
        }
        for (int j = 0; j <= n; j++) {
            dp[0][j] = j;
        }
        for (int i = 1; i <= m; i++) {
            for (int j = 1; j <= n; j++) {
                int cost = intersects(a.get(i - 1), b.get(j - 1)) ? 0 : 1;
                dp[i][j] = Math.min(
                        Math.min(dp[i - 1][j] + 1, dp[i][j - 1] + 1),
                        dp[i - 1][j - 1] + cost);
            }
        }
        int maxLen = Math.max(m, n);
        return maxLen == 0 ? 1.0 : 1.0 - ((double) dp[m][n] / maxLen);
    }

    private static double stringSimilarity(String a, String b) {
        if (a.equals(b)) {
            return 1.0;
        }
        int m = a.length();
        int n = b.length();
        if (m == 0 || n == 0) {
            return 0.0;
        }
        int[][] dp = new int[m + 1][n + 1];
        for (int i = 0; i <= m; i++) {
            dp[i][0] = i;
        }
        for (int j = 0; j <= n; j++) {
            dp[0][j] = j;
        }
        for (int i = 1; i <= m; i++) {
            char ca = a.charAt(i - 1);
            for (int j = 1; j <= n; j++) {
                int cost = (ca == b.charAt(j - 1)) ? 0 : 1;
                dp[i][j] = Math.min(
                        Math.min(dp[i - 1][j] + 1, dp[i][j - 1] + 1),
                        dp[i - 1][j - 1] + cost);
            }
        }
        return 1.0 - ((double) dp[m][n] / Math.max(m, n));
    }

    private static boolean isAsciiAlphaNumeric(int cp) {
        return (cp >= 'a' && cp <= 'z') || (cp >= 'A' && cp <= 'Z') || (cp >= '0' && cp <= '9');
    }
}
