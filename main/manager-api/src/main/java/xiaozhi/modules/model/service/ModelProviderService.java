package xiaozhi.modules.model.service;

import java.util.Collection;
import java.util.List;

import xiaozhi.common.page.PageData;
import xiaozhi.modules.model.dto.ModelProviderDTO;

public interface ModelProviderService {

    List<ModelProviderDTO> getPluginList();

    /**
     * 获取插件列表。agentId 不为空时，额外带上该智能体已绑定的知识库，不限创建人。
     *
     * @param agentId 智能体 ID，可为空
     * @return 插件与知识库
     */
    List<ModelProviderDTO> getPluginList(String agentId);

    ModelProviderDTO getById(String id);

    List<ModelProviderDTO> getPluginListByIds(Collection<String> ids);

    List<ModelProviderDTO> getListByModelType(String modelType);

    ModelProviderDTO add(ModelProviderDTO modelProviderDTO);

    ModelProviderDTO edit(ModelProviderDTO modelProviderDTO);

    void delete(String id);

    void delete(List<String> id);

    PageData<ModelProviderDTO> getListPage(ModelProviderDTO modelProviderDTO, String page, String limit);

    List<ModelProviderDTO> getList(String modelType, String provideCode);
}
