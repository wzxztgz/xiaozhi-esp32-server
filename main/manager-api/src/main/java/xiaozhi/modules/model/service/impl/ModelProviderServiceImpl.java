package xiaozhi.modules.model.service.impl;

import java.util.ArrayList;
import java.util.Collection;
import java.util.Date;
import java.util.HashMap;
import java.util.HashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;

import org.apache.commons.lang3.StringUtils;
import org.springframework.stereotype.Service;

import com.baomidou.mybatisplus.core.conditions.query.LambdaQueryWrapper;
import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.metadata.IPage;

import cn.hutool.json.JSONArray;
import lombok.AllArgsConstructor;
import xiaozhi.common.constant.Constant;
import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.common.page.PageData;
import xiaozhi.common.service.impl.BaseServiceImpl;
import xiaozhi.common.user.UserDetail;
import xiaozhi.common.utils.ConvertUtils;
import xiaozhi.modules.agent.dao.AgentDao;
import xiaozhi.modules.agent.dao.AgentPluginMappingMapper;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.entity.AgentPluginMapping;
import xiaozhi.modules.knowledge.dao.KnowledgeBaseDao;
import xiaozhi.modules.knowledge.entity.KnowledgeBaseEntity;
import xiaozhi.modules.model.dao.ModelProviderDao;
import xiaozhi.modules.model.dto.ModelProviderDTO;
import xiaozhi.modules.model.entity.ModelProviderEntity;
import xiaozhi.modules.model.service.ModelProviderService;
import xiaozhi.modules.security.user.SecurityUser;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.enums.UserRoleTypeEnum;

@Service
@AllArgsConstructor
public class ModelProviderServiceImpl extends BaseServiceImpl<ModelProviderDao, ModelProviderEntity>
        implements ModelProviderService {

    private final ModelProviderDao modelProviderDao;
    private final KnowledgeBaseDao knowledgeBaseDao;
    private final AgentDao agentDao;
    private final AgentPluginMappingMapper agentPluginMappingMapper;

    @Override
    public List<ModelProviderDTO> getPluginList() {
        return getPluginList(null);
    }

    @Override
    public List<ModelProviderDTO> getPluginList(String agentId) {
        // 1. 获取插件列表
        LambdaQueryWrapper<ModelProviderEntity> queryWrapper = new LambdaQueryWrapper<>();
        queryWrapper.eq(ModelProviderEntity::getModelType, "Plugin");
        List<ModelProviderEntity> providerEntities = modelProviderDao.selectList(queryWrapper);
        List<ModelProviderDTO> converted = ConvertUtils.sourceToTarget(providerEntities, ModelProviderDTO.class);
        List<ModelProviderDTO> resultList = converted == null ? new ArrayList<>() : new ArrayList<>(converted);

        // 2. 当前用户自己的知识库，加上该智能体已经绑定的知识库（可以是超管创建的）
        UserDetail userDetail = SecurityUser.getUser();
        Set<String> includedKnowledgeBaseIds = new HashSet<>();
        if (userDetail != null && userDetail.getId() != null) {
            LambdaQueryWrapper<KnowledgeBaseEntity> kbQueryWrapper = new LambdaQueryWrapper<>();
            kbQueryWrapper.eq(KnowledgeBaseEntity::getCreator, userDetail.getId());
            kbQueryWrapper.eq(KnowledgeBaseEntity::getStatus, 1);
            appendKnowledgeBases(resultList, includedKnowledgeBaseIds, knowledgeBaseDao.selectList(kbQueryWrapper),
                    null);
        }
        if (StringUtils.isNotBlank(agentId) && canReadAgent(agentId, userDetail)) {
            List<AgentPluginMapping> mappings = agentPluginMappingMapper.selectList(
                    new QueryWrapper<AgentPluginMapping>().eq("agent_id", agentId).select("plugin_id"));
            List<String> pluginIds = new ArrayList<>();
            if (mappings != null) {
                for (AgentPluginMapping mapping : mappings) {
                    if (mapping != null && StringUtils.isNotBlank(mapping.getPluginId())
                            && !includedKnowledgeBaseIds.contains(mapping.getPluginId())) {
                        pluginIds.add(mapping.getPluginId());
                    }
                }
            }
            if (!pluginIds.isEmpty()) {
                LambdaQueryWrapper<KnowledgeBaseEntity> boundQuery = new LambdaQueryWrapper<>();
                boundQuery.and(wrapper -> wrapper.in(KnowledgeBaseEntity::getId, pluginIds)
                        .or()
                        .in(KnowledgeBaseEntity::getDatasetId, pluginIds));
                boundQuery.and(wrapper -> wrapper.isNull(KnowledgeBaseEntity::getStatus)
                        .or()
                        .eq(KnowledgeBaseEntity::getStatus, 1));
                appendKnowledgeBases(resultList, includedKnowledgeBaseIds, knowledgeBaseDao.selectList(boundQuery),
                        new HashSet<>(pluginIds));
            }
        }

        return resultList;
    }

    private void appendKnowledgeBases(List<ModelProviderDTO> resultList, Set<String> includedIds,
            List<KnowledgeBaseEntity> knowledgeBases, Set<String> mappedPluginIds) {
        if (knowledgeBases == null) {
            return;
        }
        for (KnowledgeBaseEntity kb : knowledgeBases) {
            if (kb == null || StringUtils.isBlank(kb.getId())
                    || includedIds.contains(kb.getId())
                    || (StringUtils.isNotBlank(kb.getDatasetId()) && includedIds.contains(kb.getDatasetId()))) {
                continue;
            }
            includedIds.add(kb.getId());
            if (StringUtils.isNotBlank(kb.getDatasetId())) {
                includedIds.add(kb.getDatasetId());
            }
            String dtoId = kb.getId();
            if (mappedPluginIds != null && !mappedPluginIds.contains(kb.getId())
                    && mappedPluginIds.contains(kb.getDatasetId())) {
                dtoId = kb.getDatasetId();
            }
            ModelProviderDTO dto = new ModelProviderDTO();
            dto.setId(dtoId);
            dto.setModelType("Rag");
            dto.setName("[知识库]" + kb.getName());
            dto.setProviderCode("ragflow");
            dto.setFields("[]");
            dto.setSort(0);
            dto.setCreateDate(kb.getCreatedAt());
            dto.setUpdateDate(kb.getUpdatedAt());
            dto.setCreator(kb.getCreator());
            dto.setUpdater(0L);
            resultList.add(dto);
        }
    }

    private boolean canReadAgent(String agentId, UserDetail user) {
        if (user == null || user.getId() == null) {
            return false;
        }
        AgentEntity agent = agentDao.selectById(agentId);
        if (agent == null) {
            return false;
        }
        if (isSuperAdmin(user)) {
            return true;
        }
        return user.getId().equals(agent.getUserId());
    }

    private boolean isSuperAdmin(UserDetail user) {
        return Integer.valueOf(SuperAdminEnum.YES.value()).equals(user.getSuperAdmin())
                || Integer.valueOf(UserRoleTypeEnum.SUPER_ADMIN.value()).equals(user.getRoleType());
    }

    @Override
    public ModelProviderDTO getById(String id) {
        ModelProviderEntity entity = modelProviderDao.selectById(id);
        return ConvertUtils.sourceToTarget(entity, ModelProviderDTO.class);
    }

    @Override
    public List<ModelProviderDTO> getPluginListByIds(Collection<String> ids) {
        LambdaQueryWrapper<ModelProviderEntity> queryWrapper = new LambdaQueryWrapper<>();
        queryWrapper.in(ModelProviderEntity::getId, ids);
        queryWrapper.eq(ModelProviderEntity::getModelType, "Plugin");
        List<ModelProviderEntity> providerEntities = modelProviderDao.selectList(queryWrapper);
        return ConvertUtils.sourceToTarget(providerEntities, ModelProviderDTO.class);
    }

    @Override
    public List<ModelProviderDTO> getListByModelType(String modelType) {

        QueryWrapper<ModelProviderEntity> queryWrapper = new QueryWrapper<>();
        queryWrapper.eq("model_type", StringUtils.isBlank(modelType) ? "" : modelType);
        queryWrapper.orderByAsc("sort");
        List<ModelProviderEntity> providerEntities = modelProviderDao.selectList(queryWrapper);
        return ConvertUtils.sourceToTarget(providerEntities, ModelProviderDTO.class);
    }

    @Override
    public PageData<ModelProviderDTO> getListPage(ModelProviderDTO modelProviderDTO, String page, String limit) {

        Map<String, Object> params = new HashMap<String, Object>();
        params.put(Constant.PAGE, page);
        params.put(Constant.LIMIT, limit);
        params.put(Constant.ORDER_FIELD, List.of("model_type", "sort"));
        params.put(Constant.ORDER, "asc");

        IPage<ModelProviderEntity> pageParam = getPage(params, null, true);

        QueryWrapper<ModelProviderEntity> wrapper = new QueryWrapper<ModelProviderEntity>();

        if (StringUtils.isNotBlank(modelProviderDTO.getModelType())) {
            wrapper.eq("model_type", modelProviderDTO.getModelType());
        }

        if (StringUtils.isNotBlank(modelProviderDTO.getName())) {
            wrapper.and(w -> w.like("name", modelProviderDTO.getName())
                    .or()
                    .like("provider_code", modelProviderDTO.getName()));
        }
        return getPageData(modelProviderDao.selectPage(pageParam, wrapper), ModelProviderDTO.class);
    }

    @Override
    public ModelProviderDTO add(ModelProviderDTO modelProviderDTO) {
        UserDetail user = SecurityUser.getUser();
        modelProviderDTO.setCreator(user.getId());
        modelProviderDTO.setUpdater(user.getId());
        modelProviderDTO.setCreateDate(new Date());
        modelProviderDTO.setUpdateDate(new Date());
        // 去除Fields左右的双引号

        modelProviderDTO.setFields(modelProviderDTO.getFields());
        ModelProviderEntity entity = ConvertUtils.sourceToTarget(modelProviderDTO, ModelProviderEntity.class);
        if (modelProviderDao.insert(entity) == 0) {
            throw new RenException(ErrorCode.ADD_DATA_FAILED);
        }

        return ConvertUtils.sourceToTarget(modelProviderDTO, ModelProviderDTO.class);
    }

    @Override
    public ModelProviderDTO edit(ModelProviderDTO modelProviderDTO) {
        UserDetail user = SecurityUser.getUser();
        modelProviderDTO.setUpdater(user.getId());
        modelProviderDTO.setUpdateDate(new Date());
        if (modelProviderDao
                .updateById(ConvertUtils.sourceToTarget(modelProviderDTO, ModelProviderEntity.class)) == 0) {
            throw new RenException(ErrorCode.UPDATE_DATA_FAILED);
        }
        return ConvertUtils.sourceToTarget(modelProviderDTO, ModelProviderDTO.class);
    }

    @Override
    public void delete(String id) {
        if (modelProviderDao.deleteById(id) == 0) {
            throw new RenException(ErrorCode.DELETE_DATA_FAILED);
        }
    }

    @Override
    public void delete(List<String> ids) {
        if (modelProviderDao.deleteByIds(ids) == 0) {
            throw new RenException(ErrorCode.DELETE_DATA_FAILED);
        }
    }

    @Override
    public List<ModelProviderDTO> getList(String modelType, String providerCode) {
        QueryWrapper<ModelProviderEntity> queryWrapper = new QueryWrapper<>();
        queryWrapper.eq("model_type", StringUtils.isBlank(modelType) ? "" : modelType);
        queryWrapper.eq("provider_code", StringUtils.isBlank(providerCode) ? "" : providerCode);
        List<ModelProviderEntity> providerEntities = modelProviderDao.selectList(queryWrapper);
        return ConvertUtils.sourceToTarget(providerEntities, ModelProviderDTO.class);
    }
}
