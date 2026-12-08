package xiaozhi.modules.knowledge.dto.document;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

import org.junit.jupiter.api.Test;

import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

class ChunkListDeserializationTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    @Test
    void acceptsRagFlowChunkPayloadShapes() throws Exception {
        String json = """
                {
                  "chunks": [{
                    "available": true,
                    "content": "产品理念",
                    "important_keywords": "",
                    "positions": [""],
                    "id": "c1",
                    "document_id": "d1"
                  }],
                  "doc": {
                    "id": "d1",
                    "name": "a.txt",
                    "chunk_method": "naive",
                    "run": "3",
                    "status": "1",
                    "parser_config": {
                      "layout_recognize": true,
                      "chunk_token_num": 128
                    }
                  },
                  "total": 1
                }
                """;

        ChunkDTO.ListVO list = objectMapper.readValue(json, ChunkDTO.ListVO.class);

        assertEquals(1L, list.getTotal());
        assertEquals("产品理念", list.getChunks().get(0).getContent());
        assertTrue(list.getChunks().get(0).getImportantKeywords().isEmpty());
        assertEquals(1, list.getChunks().get(0).getPositions().size());
        assertEquals(DocumentDTO.InfoVO.RunStatus.DONE, list.getDoc().getRun());
        assertEquals("DeepDOC", list.getDoc().getParserConfig().getLayoutRecognize());
    }

    @Test
    void updateRequestOmitsNullFields() throws Exception {
        ChunkDTO.UpdateReq req = ChunkDTO.UpdateReq.builder()
                .content("修改后的片段")
                .build();

        JsonNode json = objectMapper.valueToTree(req);

        assertEquals("修改后的片段", json.get("content").asText());
        assertFalse(json.has("important_keywords"));
        assertFalse(json.has("available"));
    }
}
