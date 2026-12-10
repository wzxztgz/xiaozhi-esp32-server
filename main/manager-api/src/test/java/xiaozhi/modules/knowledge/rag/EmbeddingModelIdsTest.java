package xiaozhi.modules.knowledge.rag;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

class EmbeddingModelIdsTest {

    @Test
    void modelNameStripsProvider() {
        assertEquals("text-embedding-v4", EmbeddingModelIds.modelName("text-embedding-v4@Tongyi-Qianwen"));
        assertTrue(EmbeddingModelIds.sameModel("text-embedding-v4", "text-embedding-v4@Tongyi-Qianwen"));
    }

    @Test
    void blankAndDifferentModelsAreNotTheSame() {
        assertFalse(EmbeddingModelIds.sameModel("", "text-embedding-v4"));
        assertFalse(EmbeddingModelIds.sameModel(null, "text-embedding-v4@Tongyi-Qianwen"));
        assertFalse(EmbeddingModelIds.sameModel("BAAI/bge-large-zh-v1.5@BAAI", "text-embedding-v4"));
    }

    @Test
    void qualifyAddsKnownProviders() {
        assertEquals("text-embedding-v4@Tongyi-Qianwen", EmbeddingModelIds.qualify("text-embedding-v4"));
        assertEquals("text-embedding-3-small@OpenAI", EmbeddingModelIds.qualify("text-embedding-3-small"));
        assertEquals("BAAI/bge-large-zh-v1.5@BAAI", EmbeddingModelIds.qualify("BAAI/bge-large-zh-v1.5"));
        assertEquals("text-embedding-v4@Tongyi-Qianwen",
                EmbeddingModelIds.qualify("text-embedding-v4@Tongyi-Qianwen"));
        assertEquals("custom-model", EmbeddingModelIds.qualify("custom-model"));
        assertTrue(EmbeddingModelIds.isQualified("text-embedding-v4@Tongyi-Qianwen"));
        assertFalse(EmbeddingModelIds.isQualified("text-embedding-v4"));
    }
}
