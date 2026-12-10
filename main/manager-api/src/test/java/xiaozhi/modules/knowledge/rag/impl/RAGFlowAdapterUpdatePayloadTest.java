package xiaozhi.modules.knowledge.rag.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import xiaozhi.modules.knowledge.dto.dataset.DatasetDTO;

class RAGFlowAdapterUpdatePayloadTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    void descriptionUpdateOmitsBlankEmbeddingModel() throws Exception {
        DatasetDTO.UpdateReq req = DatasetDTO.UpdateReq.builder()
                .name("user_xatom产品认知")
                .description("更新后的描述")
                .embeddingModel("")
                .avatar("  ")
                .permission("me")
                .chunkMethod("naive")
                .build();

        RAGFlowAdapter.prepareUpdateRequest(req);
        JsonNode json = objectMapper.valueToTree(req);

        assertEquals("user_xatom产品认知", json.get("name").asText());
        assertEquals("更新后的描述", json.get("description").asText());
        assertEquals("me", json.get("permission").asText());
        assertEquals("naive", json.get("chunk_method").asText());
        assertFalse(json.has("embedding_model"));
        assertFalse(json.has("avatar"));
        assertFalse(json.has("parser_config"));
        assertFalse(json.has("pagerank"));
    }

    @Test
    void explicitEmbeddingModelIsKept() throws Exception {
        DatasetDTO.UpdateReq req = DatasetDTO.UpdateReq.builder()
                .name("kb")
                .embeddingModel("BAAI/bge-large-zh-v1.5@BAAI")
                .build();

        RAGFlowAdapter.prepareUpdateRequest(req);
        JsonNode json = objectMapper.valueToTree(req);

        assertTrue(json.has("embedding_model"));
        assertEquals("BAAI/bge-large-zh-v1.5@BAAI", json.get("embedding_model").asText());
    }

    @Test
    void bareEmbeddingModelGetsProviderSuffix() throws Exception {
        DatasetDTO.UpdateReq req = DatasetDTO.UpdateReq.builder()
                .name("kb")
                .embeddingModel("text-embedding-v4")
                .build();

        RAGFlowAdapter.prepareUpdateRequest(req);
        JsonNode json = objectMapper.valueToTree(req);

        assertEquals("text-embedding-v4@Tongyi-Qianwen", json.get("embedding_model").asText());
        assertEquals("text-embedding-v4@Tongyi-Qianwen",
                RAGFlowAdapter.embeddingModelForRequest("text-embedding-v4"));
    }

    @Test
    void createUsesSentenceDelimiterInsteadOfFixedChunks() throws Exception {
        DatasetDTO.CreateReq req = DatasetDTO.CreateReq.builder()
                .name("xatom产品认知")
                .chunkMethod("naive")
                .build();

        RAGFlowAdapter.applyDefaultParserConfig(req);
        JsonNode json = objectMapper.valueToTree(req.getParserConfig());

        assertEquals(512, json.get("chunk_token_num").asInt());
        assertEquals("\n!?;。；！？", json.get("delimiter").asText());
        assertFalse(json.get("raptor").get("use_raptor").asBoolean());
        assertFalse(json.get("graphrag").get("use_graphrag").asBoolean());
        assertFalse(json.has("layout_recognize"));
    }

    @Test
    void explicitParserConfigIsKept() {
        DatasetDTO.ParserConfig custom = DatasetDTO.ParserConfig.builder()
                .chunkTokenNum(256)
                .delimiter("\n")
                .build();
        DatasetDTO.CreateReq req = DatasetDTO.CreateReq.builder()
                .name("kb")
                .parserConfig(custom)
                .build();

        RAGFlowAdapter.applyDefaultParserConfig(req);

        assertEquals(256, req.getParserConfig().getChunkTokenNum());
        assertEquals("\n", req.getParserConfig().getDelimiter());
    }
}
