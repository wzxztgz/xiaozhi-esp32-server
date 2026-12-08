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
}
