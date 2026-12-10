package xiaozhi.modules.knowledge.rag;

import org.apache.commons.lang3.StringUtils;

/**
 * RAGFlow 比较嵌入模型时只看 {@code @} 前面的模型名。
 */
public final class EmbeddingModelIds {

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

    public static boolean sameModel(String left, String right) {
        String leftName = modelName(left);
        return StringUtils.isNotBlank(leftName) && leftName.equals(modelName(right));
    }
}
