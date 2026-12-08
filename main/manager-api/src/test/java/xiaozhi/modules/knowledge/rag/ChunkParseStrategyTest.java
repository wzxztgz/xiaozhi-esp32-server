package xiaozhi.modules.knowledge.rag;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

class ChunkParseStrategyTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    void blankStrategyUsesSentenceDelimiter() throws Exception {
        ChunkParseStrategy.Spec spec = ChunkParseStrategy.resolve(null, null);
        JsonNode json = objectMapper.valueToTree(spec.parserConfig());

        assertEquals("sentence", spec.id());
        assertEquals("naive", spec.chunkMethod());
        assertEquals(512, json.get("chunk_token_num").asInt());
        assertEquals("\n!?;。；！？", json.get("delimiter").asText());
        assertFalse(json.get("raptor").get("use_raptor").asBoolean());
        assertFalse(json.get("graphrag").get("use_graphrag").asBoolean());
    }

    @Test
    void paragraphKeepsOnlyNewline() {
        ChunkParseStrategy.Spec spec = ChunkParseStrategy.resolve("paragraph", 256);

        assertEquals("naive", spec.chunkMethod());
        assertEquals("\n", spec.parserConfig().getDelimiter());
        assertEquals(256, spec.parserConfig().getChunkTokenNum());
    }

    @Test
    void fineDefaultsToShorterChunks() {
        ChunkParseStrategy.Spec spec = ChunkParseStrategy.resolve("fine", null);

        assertEquals(128, spec.parserConfig().getChunkTokenNum());
        assertEquals("\n!?;。；！？", spec.parserConfig().getDelimiter());
    }

    @Test
    void oneUsesWholeDocumentMethod() {
        ChunkParseStrategy.Spec spec = ChunkParseStrategy.resolve("one", 128);

        assertEquals("one", spec.chunkMethod());
        assertNull(spec.parserConfig().getChunkTokenNum());
        assertNull(spec.parserConfig().getDelimiter());
        assertFalse(spec.parserConfig().getRaptor().getUseRaptor());
    }

    @Test
    void rejectsUnknownStrategyAndTokenRange() {
        assertThrows(IllegalArgumentException.class, () -> ChunkParseStrategy.resolve("semantic", null));
        assertThrows(IllegalArgumentException.class, () -> ChunkParseStrategy.resolve("sentence", 0));
        assertTrue(ChunkParseStrategy.usesTokenLimit("sentence"));
        assertFalse(ChunkParseStrategy.usesTokenLimit("qa"));
    }
}
