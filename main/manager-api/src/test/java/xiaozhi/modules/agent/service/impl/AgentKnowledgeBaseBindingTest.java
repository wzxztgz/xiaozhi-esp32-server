package xiaozhi.modules.agent.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.when;

import java.util.ArrayList;
import java.util.List;
import java.util.Set;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.MockedStatic;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;

import cn.hutool.json.JSONObject;
import xiaozhi.common.user.UserDetail;
import xiaozhi.modules.agent.dao.AgentDao;
import xiaozhi.modules.agent.dao.AgentPluginMappingMapper;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.entity.AgentPluginMapping;
import xiaozhi.modules.knowledge.dao.KnowledgeBaseDao;
import xiaozhi.modules.knowledge.entity.KnowledgeBaseEntity;
import xiaozhi.modules.knowledge.service.KnowledgeBaseService;
import xiaozhi.modules.model.dao.ModelProviderDao;
import xiaozhi.modules.model.dto.ModelProviderDTO;
import xiaozhi.modules.model.entity.ModelConfigEntity;
import xiaozhi.modules.model.entity.ModelProviderEntity;
import xiaozhi.modules.model.service.ModelConfigService;
import xiaozhi.modules.model.service.impl.ModelProviderServiceImpl;
import xiaozhi.modules.security.user.SecurityUser;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.enums.UserRoleTypeEnum;

@DisplayName("智能体绑定的知识库不按创建人隔离")
class AgentKnowledgeBaseBindingTest {

    @BeforeAll
    static void initMybatisPlusLambdaCache() {
        MybatisConfiguration configuration = new MybatisConfiguration();
        MapperBuilderAssistant assistant = new MapperBuilderAssistant(configuration, "");
        TableInfoHelper.initTableInfo(assistant, ModelProviderEntity.class);
        TableInfoHelper.initTableInfo(assistant, KnowledgeBaseEntity.class);
    }

    @Test
    @DisplayName("设备配置把其他用户创建的知识库下发为 search_from_ragflow")
    void deviceConfigIncludesKnowledgeBaseCreatedByAnotherUser() {
        AgentPluginMappingMapper mapper = mock(AgentPluginMappingMapper.class);
        KnowledgeBaseService knowledgeBaseService = mock(KnowledgeBaseService.class);
        ModelConfigService modelConfigService = mock(ModelConfigService.class);
        AgentPluginMappingServiceImpl service = new AgentPluginMappingServiceImpl(
                mapper, knowledgeBaseService, modelConfigService);

        AgentPluginMapping mapping = new AgentPluginMapping();
        mapping.setPluginId("dataset-admin");
        mapping.setProviderCode(null);
        when(mapper.selectPluginsByAgentId("agent-200")).thenReturn(new ArrayList<>(List.of(mapping)));

        KnowledgeBaseEntity knowledgeBase = new KnowledgeBaseEntity();
        knowledgeBase.setId("kb-local");
        knowledgeBase.setDatasetId("dataset-admin");
        knowledgeBase.setName("超管知识库");
        knowledgeBase.setDescription("产品说明");
        knowledgeBase.setCreator(1L);
        knowledgeBase.setRagModelId("RAG_RAGFlow");
        when(knowledgeBaseService.findByIdOrDatasetId("dataset-admin")).thenReturn(knowledgeBase);

        ModelConfigEntity modelConfig = new ModelConfigEntity();
        modelConfig.setModelCode("ragflow");
        JSONObject configJson = new JSONObject();
        configJson.put("base_url", "http://ragflow");
        configJson.put("api_key", "ragflow-key");
        modelConfig.setConfigJson(configJson);
        when(modelConfigService.getModelByIdFromCache("RAG_RAGFlow")).thenReturn(modelConfig);

        List<AgentPluginMapping> params = service.agentPluginParamsByAgentId("agent-200", 200L);

        assertEquals(1, params.size());
        assertEquals("search_from_ragflow", params.get(0).getProviderCode());
        assertTrue(params.get(0).getParamInfo().contains("dataset-admin"));
        assertFalse(params.get(0).getParamInfo().contains("similarity_threshold"));
        assertFalse(params.get(0).getParamInfo().contains("rerank_id"));
    }

    @Test
    @DisplayName("知识库保存了召回参数时，设备检索带上这些参数且不指定重排序模型")
    void deviceConfigIncludesRetrievalParamsWithoutRerankModel() {
        AgentPluginMappingMapper mapper = mock(AgentPluginMappingMapper.class);
        KnowledgeBaseService knowledgeBaseService = mock(KnowledgeBaseService.class);
        ModelConfigService modelConfigService = mock(ModelConfigService.class);
        AgentPluginMappingServiceImpl service = new AgentPluginMappingServiceImpl(
                mapper, knowledgeBaseService, modelConfigService);

        AgentPluginMapping mapping = new AgentPluginMapping();
        mapping.setPluginId("dataset-admin");
        when(mapper.selectPluginsByAgentId("agent-200")).thenReturn(new ArrayList<>(List.of(mapping)));

        KnowledgeBaseEntity knowledgeBase = new KnowledgeBaseEntity();
        knowledgeBase.setDatasetId("dataset-admin");
        knowledgeBase.setName("超管知识库");
        knowledgeBase.setDescription("产品说明");
        knowledgeBase.setRagModelId("RAG_RAGFlow");
        knowledgeBase.setSimilarityThreshold(0.35f);
        knowledgeBase.setVectorSimilarityWeight(0.5f);
        knowledgeBase.setTopK(128);
        when(knowledgeBaseService.findByIdOrDatasetId("dataset-admin")).thenReturn(knowledgeBase);

        ModelConfigEntity modelConfig = new ModelConfigEntity();
        modelConfig.setModelCode("ragflow");
        JSONObject configJson = new JSONObject();
        configJson.put("base_url", "http://ragflow");
        configJson.put("api_key", "ragflow-key");
        modelConfig.setConfigJson(configJson);
        when(modelConfigService.getModelByIdFromCache("RAG_RAGFlow")).thenReturn(modelConfig);

        List<AgentPluginMapping> params = service.agentPluginParamsByAgentId("agent-200", 200L);

        assertTrue(params.get(0).getParamInfo().contains("similarity_threshold"));
        assertTrue(params.get(0).getParamInfo().contains("128"));
        assertTrue(params.get(0).getParamInfo().contains("top_k"));
        assertFalse(params.get(0).getParamInfo().contains("rerank_id"));
    }

    @Test
    @DisplayName("同一连接下召回参数不一致时不指定该项")
    void deviceConfigOmitsConflictingRetrievalParams() {
        AgentPluginMappingMapper mapper = mock(AgentPluginMappingMapper.class);
        KnowledgeBaseService knowledgeBaseService = mock(KnowledgeBaseService.class);
        ModelConfigService modelConfigService = mock(ModelConfigService.class);
        AgentPluginMappingServiceImpl service = new AgentPluginMappingServiceImpl(
                mapper, knowledgeBaseService, modelConfigService);

        AgentPluginMapping first = new AgentPluginMapping();
        first.setPluginId("dataset-a");
        AgentPluginMapping second = new AgentPluginMapping();
        second.setPluginId("dataset-b");
        when(mapper.selectPluginsByAgentId("agent-200"))
                .thenReturn(new ArrayList<>(List.of(first, second)));

        KnowledgeBaseEntity left = new KnowledgeBaseEntity();
        left.setDatasetId("dataset-a");
        left.setName("甲");
        left.setDescription("说明甲");
        left.setRagModelId("RAG_RAGFlow");
        left.setSimilarityThreshold(0.2f);
        left.setTopK(128);
        KnowledgeBaseEntity right = new KnowledgeBaseEntity();
        right.setDatasetId("dataset-b");
        right.setName("乙");
        right.setDescription("说明乙");
        right.setRagModelId("RAG_RAGFlow");
        right.setSimilarityThreshold(0.8f);
        right.setTopK(128);
        when(knowledgeBaseService.findByIdOrDatasetId("dataset-a")).thenReturn(left);
        when(knowledgeBaseService.findByIdOrDatasetId("dataset-b")).thenReturn(right);

        ModelConfigEntity modelConfig = new ModelConfigEntity();
        modelConfig.setModelCode("ragflow");
        JSONObject configJson = new JSONObject();
        configJson.put("base_url", "http://ragflow");
        configJson.put("api_key", "ragflow-key");
        modelConfig.setConfigJson(configJson);
        when(modelConfigService.getModelByIdFromCache("RAG_RAGFlow")).thenReturn(modelConfig);

        List<AgentPluginMapping> params = service.agentPluginParamsByAgentId("agent-200", 200L);

        assertEquals(1, params.size());
        assertFalse(params.get(0).getParamInfo().contains("similarity_threshold"));
        assertTrue(params.get(0).getParamInfo().contains("top_k"));
    }

    @Test
    @DisplayName("已发布的知识库不挂载也会下发给任意智能体")
    void publishedKnowledgeBaseAppliesWithoutPluginMapping() {
        AgentPluginMappingMapper mapper = mock(AgentPluginMappingMapper.class);
        KnowledgeBaseService knowledgeBaseService = mock(KnowledgeBaseService.class);
        ModelConfigService modelConfigService = mock(ModelConfigService.class);
        AgentPluginMappingServiceImpl service = new AgentPluginMappingServiceImpl(
                mapper, knowledgeBaseService, modelConfigService);

        when(mapper.selectPluginsByAgentId("agent-any")).thenAnswer(call -> new ArrayList<>());

        KnowledgeBaseEntity published = new KnowledgeBaseEntity();
        published.setId("kb-published");
        published.setDatasetId("dataset-published");
        published.setName("公共知识库");
        published.setDescription("全员资料");
        published.setCreator(1L);
        published.setStatus(1);
        published.setPublished(1);
        published.setRagModelId("RAG_RAGFlow");
        when(knowledgeBaseService.listPublished()).thenReturn(List.of(published));

        ModelConfigEntity modelConfig = new ModelConfigEntity();
        modelConfig.setModelCode("ragflow");
        JSONObject configJson = new JSONObject();
        configJson.put("base_url", "http://ragflow");
        configJson.put("api_key", "ragflow-key");
        modelConfig.setConfigJson(configJson);
        when(modelConfigService.getModelByIdFromCache("RAG_RAGFlow")).thenReturn(modelConfig);

        List<AgentPluginMapping> params = service.agentPluginParamsByAgentId("agent-any", 42L);

        assertEquals(1, params.size());
        assertEquals("search_from_ragflow", params.get(0).getProviderCode());
        assertTrue(params.get(0).getParamInfo().contains("dataset-published"));

        published.setExcludedUserIds("42,9007199254740993");
        assertTrue(service.agentPluginParamsByAgentId("agent-any", 42L).isEmpty());
        assertEquals(1, service.agentPluginParamsByAgentId("agent-any", 2L).size());

        AgentPluginMapping binding = new AgentPluginMapping();
        binding.setPluginId("kb-published");
        when(mapper.selectPluginsByAgentId("agent-any"))
                .thenAnswer(call -> new ArrayList<>(List.of(binding)));
        when(knowledgeBaseService.findByIdOrDatasetId("kb-published")).thenReturn(published);
        assertTrue(service.agentPluginParamsByAgentId("agent-any", 42L).isEmpty());
        assertEquals(1, service.agentPluginParamsByAgentId("agent-any", 2L).size());

        published.setPublished(0);
        when(knowledgeBaseService.listPublished()).thenReturn(List.of());
        assertEquals(1, service.agentPluginParamsByAgentId("agent-any", 42L).size());
    }

    @Test
    @DisplayName("普通用户保存时识别出不属于自己的知识库")
    void foreignKnowledgeBaseIdsKeepsAnotherUsersKnowledgeBase() {
        KnowledgeBaseService knowledgeBaseService = mock(KnowledgeBaseService.class);
        AgentPluginMappingServiceImpl service = new AgentPluginMappingServiceImpl(
                mock(AgentPluginMappingMapper.class), knowledgeBaseService, mock(ModelConfigService.class));

        KnowledgeBaseEntity foreign = new KnowledgeBaseEntity();
        foreign.setCreator(1L);
        KnowledgeBaseEntity own = new KnowledgeBaseEntity();
        own.setCreator(200L);
        when(knowledgeBaseService.findByIdOrDatasetId("dataset-admin")).thenReturn(foreign);
        when(knowledgeBaseService.findByIdOrDatasetId("dataset-own")).thenReturn(own);

        Set<String> foreignIds = service.foreignKnowledgeBaseIds(List.of("dataset-admin", "dataset-own"), 200L);

        assertTrue(foreignIds.contains("dataset-admin"));
        assertFalse(foreignIds.contains("dataset-own"));
    }

    @Test
    @DisplayName("插件列表带上当前智能体已绑定、但由其他用户创建的知识库")
    void pluginListIncludesBoundKnowledgeBaseForAgentOwner() {
        ModelProviderDao modelProviderDao = mock(ModelProviderDao.class);
        KnowledgeBaseDao knowledgeBaseDao = mock(KnowledgeBaseDao.class);
        AgentDao agentDao = mock(AgentDao.class);
        AgentPluginMappingMapper mappingMapper = mock(AgentPluginMappingMapper.class);
        ModelProviderServiceImpl service = new ModelProviderServiceImpl(
                modelProviderDao, knowledgeBaseDao, agentDao, mappingMapper);

        when(modelProviderDao.selectList(any())).thenReturn(List.of());

        KnowledgeBaseEntity bound = new KnowledgeBaseEntity();
        bound.setId("kb-admin");
        bound.setDatasetId("dataset-admin");
        bound.setName("超管知识库");
        bound.setCreator(1L);
        bound.setStatus(1);
        when(knowledgeBaseDao.selectList(any())).thenReturn(List.of(), List.of(bound));

        AgentEntity agent = new AgentEntity();
        agent.setId("agent-200");
        agent.setUserId(200L);
        when(agentDao.selectById("agent-200")).thenReturn(agent);

        AgentPluginMapping mapping = new AgentPluginMapping();
        mapping.setPluginId("dataset-admin");
        when(mappingMapper.selectList(any())).thenReturn(List.of(mapping));

        UserDetail owner = new UserDetail();
        owner.setId(200L);
        owner.setSuperAdmin(SuperAdminEnum.NO.value());
        owner.setRoleType(UserRoleTypeEnum.USER.value());

        try (MockedStatic<SecurityUser> securityUser = mockStatic(SecurityUser.class)) {
            securityUser.when(SecurityUser::getUser).thenReturn(owner);
            List<ModelProviderDTO> plugins = service.getPluginList("agent-200");
            assertTrue(plugins.stream().anyMatch(item -> "dataset-admin".equals(item.getId())
                    && Long.valueOf(1L).equals(item.getCreator())
                    && "Rag".equals(item.getModelType())));
        }
    }
}
