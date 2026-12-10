package xiaozhi.modules.knowledge.rag;

import java.util.Map;

import org.apache.commons.lang3.StringUtils;

/**
 * RAGFlow 要求嵌入模型标识为 {@code <model_name>@<provider>}。
 * 比较两个库是否能一起检索时，只看 {@code @} 前面的模型名。
 */
public final class EmbeddingModelIds {

    private static final Map<String, String> KNOWN_PROVIDERS = Map.of(
            "text-embedding-v2", "Tongyi-Qianwen",
            "text-embedding-v3", "Tongyi-Qianwen",
            "text-embedding-v4", "Tongyi-Qianwen",
            "text-embedding-3-small", "OpenAI",
            "text-embedding-3-large", "OpenAI",
            "text-embedding-ada-002", "OpenAI");

    private EmbeddingModelIds() {
    }

    public static String modelName(String embeddingModel) {
        if (StringUtils.isBlank(embeddingModel)) {
            return "";
        }
        String trimmed = embeddingModel.trim();
        int at = trimmed.lastIndexOf('@');
        if (at <= 0) {
            return trimmed;
        }
        return trimmed.substring(0, at);
    }

    public static String provider(String embeddingModel) {
        if (StringUtils.isBlank(embeddingModel)) {
            return "";
        }
        String trimmed = embeddingModel.trim();
        int at = trimmed.lastIndexOf('@');
        if (at <= 0 || at >= trimmed.length() - 1) {
            return "";
        }
        return trimmed.substring(at + 1).trim();
    }

    public static boolean isQualified(String embeddingModel) {
        return StringUtils.isNotBlank(modelName(embeddingModel)) && StringUtils.isNotBlank(provider(embeddingModel));
    }

    /**
     * 把缺厂商的常用模型补成 RAGFlow 接受的标识。已经带 {@code @} 的原样返回。
     */
    public static String qualify(String embeddingModel) {
        if (StringUtils.isBlank(embeddingModel)) {
            return embeddingModel;
        }
        String trimmed = embeddingModel.trim();
        if (isQualified(trimmed)) {
            return trimmed;
        }
        String provider = KNOWN_PROVIDERS.get(trimmed);
        if (provider == null && trimmed.startsWith("BAAI/")) {
            provider = "BAAI";
        }
        if (provider == null) {
            return trimmed;
        }
        return trimmed + "@" + provider;
    }

    public static boolean sameModel(String left, String right) {
        String leftName = modelName(left);
        return StringUtils.isNotBlank(leftName) && leftName.equals(modelName(right));
    }
}
