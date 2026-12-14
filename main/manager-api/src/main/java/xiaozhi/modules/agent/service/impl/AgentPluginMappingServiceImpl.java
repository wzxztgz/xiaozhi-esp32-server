package xiaozhi.modules.agent.service.impl;

import java.util.ArrayList;
import java.util.Collection;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.Set;

import org.apache.commons.lang3.StringUtils;
import org.springframework.stereotype.Service;

import com.baomidou.mybatisplus.core.conditions.update.UpdateWrapper;
import com.baomidou.mybatisplus.spring.repository.CrudRepository;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import xiaozhi.common.utils.ExcludedAccounts;
import xiaozhi.common.utils.JsonUtils;
import xiaozhi.modules.agent.dao.AgentPluginMappingMapper;
import xiaozhi.modules.agent.entity.AgentPluginMapping;
import xiaozhi.modules.agent.service.AgentPluginMappingService;
import xiaozhi.modules.knowledge.entity.KnowledgeBaseEntity;
import xiaozhi.modules.knowledge.service.KnowledgeBaseService;
import xiaozhi.modules.model.entity.ModelConfigEntity;
import xiaozhi.modules.model.service.ModelConfigService;

/**
 * @description 针对表【ai_agent_plugin_mapping(Agent与插件的唯一映射表)】的数据库操作Service实现
 * @createDate 2025-05-25 22:33:17
 */
@Service
@RequiredArgsConstructor
@Slf4j
public class AgentPluginMappingServiceImpl extends CrudRepository<AgentPluginMappingMapper, AgentPluginMapping>
        implements AgentPluginMappingService {
    private final AgentPluginMappingMapper agentPluginMappingMapper;
    private final KnowledgeBaseService knowledgeBaseService;
    private final ModelConfigService modelConfigService;

    @Override
    public List<AgentPluginMapping> agentPluginParamsByAgentId(String agentId, Long accountId) {
        List<AgentPluginMapping> list = agentPluginMappingMapper.selectPluginsByAgentId(agentId);
        if (list == null) {
            list = new ArrayList<>();
        }
        Map<String, List<KnowledgeBaseEntity>> knowledgeBaseMap = new HashMap<>();
        Map<String, ModelConfigEntity> modelConfigMap = new HashMap<>();
        for (int i = list.size() - 1; i >= 0; i--) {
            AgentPluginMapping mapping = list.get(i);
            if (StringUtils.isBlank(mapping.getProviderCode())) {
                // 查询知识库插件参数
                // 知识库跟智能体绑定，不看创建人。超管配上的库也要下发给用户设备。
                KnowledgeBaseEntity knowledgeBaseEntity = knowledgeBaseService
                        .findByIdOrDatasetId(mapping.getPluginId());
                if (knowledgeBaseEntity == null
                        || (Integer.valueOf(1).equals(knowledgeBaseEntity.getPublished())
                                && ExcludedAccounts.contains(knowledgeBaseEntity.getExcludedUserIds(), accountId))) {
                    list.remove(i);
                    continue;
                }
                ModelConfigEntity modelConfigEntity = modelConfigService
                        .getModelByIdFromCache(knowledgeBaseEntity.getRagModelId());
                if (modelConfigEntity == null) {
                    list.remove(i);
                    continue;
                }
                List<KnowledgeBaseEntity> knowledgeBaseList = knowledgeBaseMap.get(modelConfigEntity.getModelCode());
                if (knowledgeBaseList == null) {
                    knowledgeBaseList = new ArrayList<>();
                }
                modelConfigMap.put(modelConfigEntity.getModelCode(), modelConfigEntity);
                knowledgeBaseList.add(knowledgeBaseEntity);
                knowledgeBaseMap.put(modelConfigEntity.getModelCode(), knowledgeBaseList);
                list.remove(i);
            }
        }
        appendPublishedKnowledgeBases(knowledgeBaseMap, modelConfigMap, accountId);
        if (knowledgeBaseMap.size() > 0) {
            for (String pluginCode : knowledgeBaseMap.keySet()) {
                List<KnowledgeBaseEntity> knowledgeBaseList = knowledgeBaseMap.get(pluginCode);
                if (knowledgeBaseList == null || knowledgeBaseList.isEmpty()) {
                    continue;
                }

                AgentPluginMapping agentPluginMapping = new AgentPluginMapping();
                agentPluginMapping.setAgentId(agentId);
                agentPluginMapping.setPluginId(pluginCode);
                agentPluginMapping.setProviderCode("search_from_" + pluginCode);
                agentPluginMapping.setId(Long.valueOf(list.size() + 1));

                Map<String, Object> paramInfo = new HashMap<>(8);
                ModelConfigEntity modelConfigEntity = modelConfigMap.get(pluginCode);
                paramInfo.put("base_url", modelConfigEntity.getConfigJson().getStr("base_url"));
                paramInfo.put("api_key", modelConfigEntity.getConfigJson().getStr("api_key"));
                paramInfo.put("dataset_ids",
                        knowledgeBaseList.stream().map(KnowledgeBaseEntity::getDatasetId).toList());
                putAgreedParam(paramInfo, "similarity_threshold", knowledgeBaseList.stream()
                        .map(KnowledgeBaseEntity::getSimilarityThreshold).toList());
                putAgreedParam(paramInfo, "vector_similarity_weight", knowledgeBaseList.stream()
                        .map(KnowledgeBaseEntity::getVectorSimilarityWeight).toList());
                putAgreedParam(paramInfo, "top_k", knowledgeBaseList.stream()
                        .map(KnowledgeBaseEntity::getTopK).toList());

                String description = "如果用户询问与【"
                        + String.join(",", knowledgeBaseList.stream().map(KnowledgeBaseEntity::getName).toList())
                        + "】涵盖的主体范围相关内容时应调用本方法，用于查询：" + String.join(",",
                                knowledgeBaseList.stream().map(KnowledgeBaseEntity::getDescription).toList());
                paramInfo.put("description", description);
                agentPluginMapping.setParamInfo(JsonUtils.toJsonString(paramInfo));
                list.add(agentPluginMapping);
            }
        }
        return list;
    }

    private <T> void putAgreedParam(Map<String, Object> paramInfo, String key, List<T> values) {
        List<T> present = values.stream().filter(Objects::nonNull).distinct().toList();
        if (present.size() == 1) {
            paramInfo.put(key, present.get(0));
        } else if (present.size() > 1) {
            log.warn("同一 RAG 连接下的知识库 {} 不一致，检索时不指定: {}", key, present);
        }
    }

    private void appendPublishedKnowledgeBases(Map<String, List<KnowledgeBaseEntity>> knowledgeBaseMap,
            Map<String, ModelConfigEntity> modelConfigMap, Long accountId) {
        List<KnowledgeBaseEntity> publishedList = knowledgeBaseService.listPublished();
        if (publishedList == null || publishedList.isEmpty()) {
            return;
        }
        Set<String> boundIds = new HashSet<>();
        for (List<KnowledgeBaseEntity> group : knowledgeBaseMap.values()) {
            if (group == null) {
                continue;
            }
            for (KnowledgeBaseEntity item : group) {
                if (item == null) {
                    continue;
                }
                if (StringUtils.isNotBlank(item.getId())) {
                    boundIds.add(item.getId());
                }
                if (StringUtils.isNotBlank(item.getDatasetId())) {
                    boundIds.add(item.getDatasetId());
                }
            }
        }
        for (KnowledgeBaseEntity knowledgeBase : publishedList) {
            if (knowledgeBase == null
                    || (knowledgeBase.getStatus() != null && knowledgeBase.getStatus() != 1)
                    || ExcludedAccounts.contains(knowledgeBase.getExcludedUserIds(), accountId)) {
                continue;
            }
            if ((StringUtils.isNotBlank(knowledgeBase.getId()) && boundIds.contains(knowledgeBase.getId()))
                    || (StringUtils.isNotBlank(knowledgeBase.getDatasetId())
                            && boundIds.contains(knowledgeBase.getDatasetId()))) {
                continue;
            }
            ModelConfigEntity modelConfigEntity = modelConfigService
                    .getModelByIdFromCache(knowledgeBase.getRagModelId());
            if (modelConfigEntity == null || StringUtils.isBlank(modelConfigEntity.getModelCode())) {
                continue;
            }
            List<KnowledgeBaseEntity> knowledgeBaseList = knowledgeBaseMap.get(modelConfigEntity.getModelCode());
            if (knowledgeBaseList == null) {
                knowledgeBaseList = new ArrayList<>();
            }
            knowledgeBaseList.add(knowledgeBase);
            knowledgeBaseMap.put(modelConfigEntity.getModelCode(), knowledgeBaseList);
            modelConfigMap.put(modelConfigEntity.getModelCode(), modelConfigEntity);
            if (StringUtils.isNotBlank(knowledgeBase.getId())) {
                boundIds.add(knowledgeBase.getId());
            }
            if (StringUtils.isNotBlank(knowledgeBase.getDatasetId())) {
                boundIds.add(knowledgeBase.getDatasetId());
            }
        }
    }

    @Override
    public Set<String> foreignKnowledgeBaseIds(Collection<String> pluginIds, Long currentUserId) {
        Set<String> foreignIds = new HashSet<>();
        if (pluginIds == null || pluginIds.isEmpty()) {
            return foreignIds;
        }
        for (String pluginId : pluginIds) {
            if (StringUtils.isBlank(pluginId)) {
                continue;
            }
            KnowledgeBaseEntity knowledgeBase = knowledgeBaseService.findByIdOrDatasetId(pluginId);
            if (knowledgeBase == null || knowledgeBase.getCreator() == null) {
                continue;
            }
            if (currentUserId == null || !currentUserId.equals(knowledgeBase.getCreator())) {
                foreignIds.add(pluginId);
            }
        }
        return foreignIds;
    }

    @Override
    public void deleteByAgentId(String agentId) {
        UpdateWrapper<AgentPluginMapping> updateWrapper = new UpdateWrapper<>();
        updateWrapper.eq("agent_id", agentId);
        agentPluginMappingMapper.delete(updateWrapper);
    }

    @Override
    public void deleteByPluginId(String pluginId) {
        UpdateWrapper<AgentPluginMapping> updateWrapper = new UpdateWrapper<>();
        updateWrapper.eq("plugin_id", pluginId);
        agentPluginMappingMapper.delete(updateWrapper);
    }

}
