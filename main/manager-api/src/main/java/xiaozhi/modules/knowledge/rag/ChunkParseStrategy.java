package xiaozhi.modules.knowledge.rag;

import java.util.Set;

import org.apache.commons.lang3.StringUtils;

import xiaozhi.modules.knowledge.dto.dataset.DatasetDTO;

/**
 * 解析时可选的切片策略。RAGFlow 0.22 没有按向量找语义边界的切法，
 * 这里把可选策略收成文档结构方法和 naive 的分隔符、长度组合。
 */
public final class ChunkParseStrategy {

    public static final String SENTENCE = "sentence";
    public static final String PARAGRAPH = "paragraph";
    public static final String FINE = "fine";
    public static final int DEFAULT_CHUNK_TOKEN_NUM = 512;
    public static final int FINE_CHUNK_TOKEN_NUM = 128;
    public static final String SENTENCE_DELIMITER = "\n!?;。；！？";
    public static final String PARAGRAPH_DELIMITER = "\n";

    private static final Set<String> NAIVE_STRATEGIES = Set.of(SENTENCE, PARAGRAPH, FINE);
    private static final Set<String> METHOD_STRATEGIES = Set.of(
            "one", "qa", "table", "paper", "book", "laws", "presentation");

    private ChunkParseStrategy() {
    }

    public record Spec(String id, String chunkMethod, DatasetDTO.ParserConfig parserConfig) {
    }

    public static Spec resolve(String strategy, Integer chunkTokenNum) {
        String id = StringUtils.isBlank(strategy) ? SENTENCE : strategy.trim().toLowerCase();
        if (NAIVE_STRATEGIES.contains(id)) {
            int tokens = chunkTokenNum == null ? defaultTokenNum(id) : chunkTokenNum;
            if (tokens < 1 || tokens > 2048) {
                throw new IllegalArgumentException("切片长度需在 1 到 2048 token 之间");
            }
            String delimiter = PARAGRAPH.equals(id) ? PARAGRAPH_DELIMITER : SENTENCE_DELIMITER;
            return new Spec(id, "naive", naiveConfig(tokens, delimiter));
        }
        if (METHOD_STRATEGIES.contains(id)) {
            return new Spec(id, id, structureConfig());
        }
        throw new IllegalArgumentException("不支持的切片策略: " + id);
    }

    public static boolean usesTokenLimit(String strategy) {
        if (StringUtils.isBlank(strategy)) {
            return true;
        }
        return NAIVE_STRATEGIES.contains(strategy.trim().toLowerCase());
    }

    private static int defaultTokenNum(String id) {
        return FINE.equals(id) ? FINE_CHUNK_TOKEN_NUM : DEFAULT_CHUNK_TOKEN_NUM;
    }

    private static DatasetDTO.ParserConfig naiveConfig(int chunkTokenNum, String delimiter) {
        return DatasetDTO.ParserConfig.builder()
                .chunkTokenNum(chunkTokenNum)
                .delimiter(delimiter)
                .raptor(disabledRaptor())
                .graphRag(disabledGraphRag())
                .build();
    }

    private static DatasetDTO.ParserConfig structureConfig() {
        return DatasetDTO.ParserConfig.builder()
                .raptor(disabledRaptor())
                .graphRag(disabledGraphRag())
                .build();
    }

    private static DatasetDTO.ParserConfig.RaptorConfig disabledRaptor() {
        return DatasetDTO.ParserConfig.RaptorConfig.builder().useRaptor(false).build();
    }

    private static DatasetDTO.ParserConfig.GraphRagConfig disabledGraphRag() {
        return DatasetDTO.ParserConfig.GraphRagConfig.builder().useGraphRag(false).build();
    }
}
