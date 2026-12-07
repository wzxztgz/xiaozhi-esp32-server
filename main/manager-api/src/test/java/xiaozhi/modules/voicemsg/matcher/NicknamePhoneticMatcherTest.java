package xiaozhi.modules.voicemsg.matcher;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.util.List;
import java.util.Optional;

import org.junit.jupiter.api.Test;

import xiaozhi.modules.voicemsg.matcher.NicknamePhoneticMatcher.FriendCandidate;
import xiaozhi.modules.voicemsg.matcher.NicknamePhoneticMatcher.MatchResult;

class NicknamePhoneticMatcherTest {

    private final NicknamePhoneticMatcher matcher = new NicknamePhoneticMatcher();

    @Test
    void matchesExactAndHomophoneNicknames() {
        List<FriendCandidate> candidates = List.of(
                new FriendCandidate("101", "小蓝", List.of("小蓝")),
                new FriendCandidate("102", "土豆", List.of("土豆")));

        Optional<MatchResult> exact = matcher.matchBest("小蓝", candidates);
        assertTrue(exact.isPresent());
        assertEquals("101", exact.get().accountId());
        assertEquals(NicknamePhoneticMatcher.SCORE_EXACT_TEXT, exact.get().score());

        // 同音异字：小兰 -> 小蓝
        Optional<MatchResult> homophone = matcher.matchBest("小兰", candidates);
        assertTrue(homophone.isPresent());
        assertEquals("101", homophone.get().accountId());
        assertEquals(NicknamePhoneticMatcher.SCORE_EXACT_PINYIN, homophone.get().score());
    }

    @Test
    void matchesFuzzyChinesePhoneticsAndPolyphones() {
        List<FriendCandidate> candidates = List.of(
                new FriendCandidate("201", "小陈", List.of("小陈")),
                new FriendCandidate("202", "张山", List.of("张山")),
                new FriendCandidate("203", "小刘", List.of("小刘")),
                new FriendCandidate("204", "小乐", List.of("小乐")));

        // 前后鼻音：小程(cheng) -> 小陈(chen)
        assertEquals("201", matcher.matchBest("小程", candidates).orElseThrow().accountId());
        // 平翘舌：张三(san) -> 张山(shan)
        assertEquals("202", matcher.matchBest("张三", candidates).orElseThrow().accountId());
        // 鼻边音：小牛(niu) -> 小刘(liu)
        assertEquals("203", matcher.matchBest("小牛", candidates).orElseThrow().accountId());
        // 多音字：乐(le/yue) -> 小月(yue)
        assertEquals("204", matcher.matchBest("小月", candidates).orElseThrow().accountId());
    }

    @Test
    void matchesBothInitialCreationNicknameAndLatestOwnerTitle() {
        // 好友加好友时叫“二狗”，最新改名“霸道总裁”
        List<FriendCandidate> candidates = List.of(
                new FriendCandidate("301", "二狗", List.of("霸道总裁")),
                new FriendCandidate("302", null, List.of("小星")));

        // 按加好友初始昵称能匹配到
        Optional<MatchResult> byInitial = matcher.matchBest("二狗", candidates);
        assertTrue(byInitial.isPresent());
        assertEquals("301", byInitial.get().accountId());

        // 按最新 owner_title 也能匹配到
        Optional<MatchResult> byLatest = matcher.matchBest("霸道总裁", candidates);
        assertTrue(byLatest.isPresent());
        assertEquals("301", byLatest.get().accountId());

        // 初始快照缺失（null）时，按最新 owner_title 匹配
        Optional<MatchResult> nullSnapshot = matcher.matchBest("小欣", candidates);
        assertTrue(nullSnapshot.isPresent());
        assertEquals("302", nullSnapshot.get().accountId());
    }

    @Test
    void rejectsUnrelatedNicknames() {
        List<FriendCandidate> candidates = List.of(
                new FriendCandidate("401", "小蓝", List.of("小蓝")),
                new FriendCandidate("402", "土豆", List.of("土豆")));

        assertTrue(matcher.matchBest("阿强", candidates).isEmpty());
        assertTrue(matcher.matchBest("大白", candidates).isEmpty());
    }
}
