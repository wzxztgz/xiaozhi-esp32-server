package xiaozhi.modules.knowledge.rag;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

class EmbeddingModelIdsTest {

    @Test
    void factorySuffixDoesNotCountAsADifferentModel() {
        assertEquals("text-embedding-v4", EmbeddingModelIds.modelName("text-embedding-v4@Tongyi-Qianwen"));
        assertTrue(EmbeddingModelIds.sameModel("text-embedding-v4", "text-embedding-v4@Tongyi-Qianwen"));
    }

    @Test
    void blankAndOtherModelsDoNotMatch() {
        assertFalse(EmbeddingModelIds.sameModel("", "text-embedding-v4"));
        assertFalse(EmbeddingModelIds.sameModel(null, "text-embedding-v4@Tongyi-Qianwen"));
        assertFalse(EmbeddingModelIds.sameModel("BAAI/bge-large-zh-v1.5@BAAI", "text-embedding-v4"));
    }
}
