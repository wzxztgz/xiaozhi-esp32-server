package xiaozhi.modules.agent.service;

import java.util.Collection;
import java.util.List;
import java.util.Set;

import com.baomidou.mybatisplus.extension.repository.IRepository;

import xiaozhi.modules.agent.entity.AgentPluginMapping;

/**
 * @description 针对表【ai_agent_plugin_mapping(Agent与插件的唯一映射表)】的数据库操作Service
 * @createDate 2025-05-25 22:33:17
 */
public interface AgentPluginMappingService extends IRepository<AgentPluginMapping> {

    /**
     * 根据智能体id获取插件参数
     *
     * @param agentId
     * @return
     */
    List<AgentPluginMapping> agentPluginParamsByAgentId(String agentId, Long accountId);

    /**
     * 找出不属于当前用户、但已经绑在智能体上的知识库插件 ID。
     * 这些映射在普通用户保存角色时需要保留。
     *
     * @param pluginIds     待检查的插件 ID
     * @param currentUserId 当前用户 ID
     * @return 其他用户创建的知识库 ID
     */
    Set<String> foreignKnowledgeBaseIds(Collection<String> pluginIds, Long currentUserId);

    /**
     * 根据智能体id删除插件参数
     *
     * @param agentId
     */
    void deleteByAgentId(String agentId);

    /**
     * 根据插件ID删除所有智能体的插件映射
     *
     * @param pluginId 插件ID
     */
    void deleteByPluginId(String pluginId);
}
