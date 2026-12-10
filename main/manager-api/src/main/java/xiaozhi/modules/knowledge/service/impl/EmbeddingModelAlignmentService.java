package xiaozhi.modules.knowledge.service.impl;

import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.UUID;

import org.apache.commons.lang3.StringUtils;
import org.springframework.stereotype.Service;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import xiaozhi.common.page.PageData;
import xiaozhi.modules.knowledge.dao.KnowledgeBaseDao;
import xiaozhi.modules.knowledge.dto.KnowledgeFilesDTO;
import xiaozhi.modules.knowledge.dto.dataset.DatasetDTO;
import xiaozhi.modules.knowledge.dto.document.DocumentDTO;
import xiaozhi.modules.knowledge.entity.KnowledgeBaseEntity;
import xiaozhi.modules.knowledge.rag.EmbeddingModelIds;
import xiaozhi.modules.knowledge.rag.KnowledgeBaseAdapter;
import xiaozhi.modules.knowledge.rag.KnowledgeBaseAdapterFactory;
import xiaozhi.modules.knowledge.rag.impl.RAGFlowAdapter;
import xiaozhi.modules.model.entity.ModelConfigEntity;
import xiaozhi.modules.model.service.ModelConfigService;
import xiaozhi.modules.sys.service.SysParamsService;

/**
 * 把所有账户已有知识库的嵌入模型对齐到当前 RAG 配置。
 * 模型名已一致时只回写本地记录。不一致且已有切片时，先清空切片再改模型，然后重新解析，原文件保留。
 */
@Slf4j
@Service
@RequiredArgsConstructor
public class EmbeddingModelAlignmentService {

    static final String PARAM_CODE = "knowledge.embedding.backfill.v1";
    private static final int DOCUMENT_PAGE_SIZE = 100;
    private static final int PARSE_BATCH_SIZE = 20;

    private final KnowledgeBaseDao knowledgeBaseDao;
    private final ModelConfigService modelConfigService;
    private final SysParamsService sysParamsService;

    public void alignAll() {
        if ("1".equals(sysParamsService.getValue(PARAM_CODE, false))) {
            log.info("已有知识库的嵌入模型已对齐，跳过");
            return;
        }
        List<KnowledgeBaseEntity> knowledgeBases = knowledgeBaseDao.selectList(new QueryWrapper<>());
        if (knowledgeBases == null || knowledgeBases.isEmpty()) {
            markFinished();
            return;
        }
        log.info("开始对齐已有知识库的嵌入模型，共 {} 个", knowledgeBases.size());
        Map<String, RAGFlowAdapter> adapters = new HashMap<>();
        Map<String, Boolean> acceptedTargets = new HashMap<>();
        boolean allOk = true;
        for (KnowledgeBaseEntity knowledgeBase : knowledgeBases) {
            try {
                if (!alignOne(knowledgeBase, adapters, acceptedTargets)) {
                    allOk = false;
                }
            } catch (Exception e) {
                allOk = false;
                log.error("对齐知识库嵌入模型失败: id={}, name={}", knowledgeBase.getId(), knowledgeBase.getName(), e);
            }
        }
        if (allOk) {
            markFinished();
        } else {
            log.warn("部分知识库嵌入模型未对齐，下次启动会继续");
        }
    }

    private void markFinished() {
        int updated = sysParamsService.updateValueByCode(PARAM_CODE, "1");
        log.info("已有知识库嵌入模型对齐完成, updated={}", updated);
    }

    private boolean alignOne(KnowledgeBaseEntity knowledgeBase, Map<String, RAGFlowAdapter> adapters,
            Map<String, Boolean> acceptedTargets) {
        if (knowledgeBase == null || StringUtils.isBlank(knowledgeBase.getDatasetId())) {
            return true;
        }
        if (StringUtils.isBlank(knowledgeBase.getRagModelId())) {
            log.warn("知识库缺少 RAG 配置，跳过并等待下次重试: id={}, name={}",
                    knowledgeBase.getId(), knowledgeBase.getName());
            return false;
        }
        RAGFlowAdapter adapter = adapters.computeIfAbsent(knowledgeBase.getRagModelId(), this::openAdapter);
        if (adapter == null) {
            return false;
        }
        String target = targetEmbedding(knowledgeBase.getRagModelId());
        DatasetDTO.InfoVO remote = adapter.getDatasetInfo(knowledgeBase.getDatasetId());
        if (remote == null) {
            log.warn("RAGFlow 上已没有该知识库，跳过: datasetId={}, name={}",
                    knowledgeBase.getDatasetId(), knowledgeBase.getName());
            return true;
        }
        if (EmbeddingModelIds.sameModel(remote.getEmbeddingModel(), target)) {
            // 上次已改模型但重新解析没完成时，本地模型仍是空的，切片也是 0。补一次解析。
            long chunkCount = remote.getChunkCount() == null ? 0L : remote.getChunkCount();
            long documentCount = remote.getDocumentCount() == null ? 0L : remote.getDocumentCount();
            if (StringUtils.isBlank(knowledgeBase.getEmbeddingModel()) && chunkCount == 0 && documentCount > 0) {
                reparse(adapter, knowledgeBase.getDatasetId(), listDocumentIds(adapter, knowledgeBase.getDatasetId()));
            }
            saveLocalEmbedding(knowledgeBase, remote.getEmbeddingModel());
            return true;
        }
        if (!acceptedTargets.computeIfAbsent(knowledgeBase.getRagModelId() + "\n" + target,
                key -> probeEmbedding(adapter, target))) {
            log.warn("RAGFlow 不接受嵌入模型 {}，未改动已有切片: datasetId={}", target, knowledgeBase.getDatasetId());
            return false;
        }

        List<String> documentIds = listDocumentIds(adapter, knowledgeBase.getDatasetId());
        long chunkCount = remote.getChunkCount() == null ? 0L : remote.getChunkCount();
        if (chunkCount > 0) {
            log.info("知识库 {} 当前嵌入模型为 {}，将清空 {} 个切片并改为 {}",
                    knowledgeBase.getName(), remote.getEmbeddingModel(), chunkCount, target);
            for (String documentId : documentIds) {
                adapter.deleteAllChunks(knowledgeBase.getDatasetId(), documentId);
            }
            DatasetDTO.InfoVO refreshed = adapter.getDatasetInfo(knowledgeBase.getDatasetId());
            long left = refreshed == null || refreshed.getChunkCount() == null ? chunkCount : refreshed.getChunkCount();
            if (left > 0) {
                log.warn("切片未清空，不能更换嵌入模型: datasetId={}, chunkCount={}",
                        knowledgeBase.getDatasetId(), left);
                return false;
            }
        }

        DatasetDTO.UpdateReq updateReq = new DatasetDTO.UpdateReq();
        updateReq.setEmbeddingModel(target);
        DatasetDTO.InfoVO updated = adapter.updateDataset(knowledgeBase.getDatasetId(), updateReq);
        String applied = updated != null && StringUtils.isNotBlank(updated.getEmbeddingModel())
                ? updated.getEmbeddingModel()
                : target;
        if (!EmbeddingModelIds.sameModel(applied, target)) {
            log.warn("嵌入模型未改成目标值: datasetId={}, applied={}, target={}",
                    knowledgeBase.getDatasetId(), applied, target);
            return false;
        }
        reparse(adapter, knowledgeBase.getDatasetId(), documentIds);
        saveLocalEmbedding(knowledgeBase, applied);
        log.info("知识库嵌入模型已对齐: name={}, datasetId={}, embedding={}",
                knowledgeBase.getName(), knowledgeBase.getDatasetId(), applied);
        return true;
    }

    private RAGFlowAdapter openAdapter(String ragModelId) {
        ModelConfigEntity modelConfig = modelConfigService.getModelByIdFromCache(ragModelId);
        if (modelConfig == null || modelConfig.getConfigJson() == null) {
            log.warn("找不到 RAG 配置: {}", ragModelId);
            return null;
        }
        Map<String, Object> config = new HashMap<>(modelConfig.getConfigJson());
        if (!config.containsKey("type")) {
            config.put("type", "ragflow");
        }
        KnowledgeBaseAdapter adapter = KnowledgeBaseAdapterFactory.getAdapter(String.valueOf(config.get("type")), config);
        if (!(adapter instanceof RAGFlowAdapter ragflowAdapter)) {
            log.warn("RAG 配置 {} 不是 RAGFlow，跳过嵌入模型对齐", ragModelId);
            return null;
        }
        return ragflowAdapter;
    }

    private String targetEmbedding(String ragModelId) {
        ModelConfigEntity modelConfig = modelConfigService.getModelByIdFromCache(ragModelId);
        if (modelConfig != null && modelConfig.getConfigJson() != null) {
            Object configured = modelConfig.getConfigJson().get("embedding_model");
            if (configured == null) {
                configured = modelConfig.getConfigJson().get("embeddingModel");
            }
            if (configured != null && StringUtils.isNotBlank(configured.toString())) {
                return EmbeddingModelIds.qualify(configured.toString().trim());
            }
        }
        return RAGFlowAdapter.DEFAULT_EMBEDDING_MODEL;
    }

    private boolean probeEmbedding(RAGFlowAdapter adapter, String target) {
        String datasetId = null;
        try {
            DatasetDTO.CreateReq createReq = new DatasetDTO.CreateReq();
            createReq.setName("embedding_probe_" + UUID.randomUUID().toString().replace("-", ""));
            createReq.setEmbeddingModel(target);
            createReq.setDescription("probe");
            DatasetDTO.InfoVO created = adapter.createDataset(createReq);
            if (created == null || StringUtils.isBlank(created.getId())) {
                return false;
            }
            datasetId = created.getId();
            return EmbeddingModelIds.sameModel(
                    StringUtils.defaultIfBlank(created.getEmbeddingModel(), target), target);
        } catch (Exception e) {
            log.warn("嵌入模型 {} 无法在 RAGFlow 创建知识库: {}", target, e.getMessage());
            return false;
        } finally {
            if (StringUtils.isNotBlank(datasetId)) {
                try {
                    adapter.deleteDataset(DatasetDTO.BatchIdReq.builder().ids(List.of(datasetId)).build());
                } catch (Exception e) {
                    log.warn("删除嵌入模型探测知识库失败: {}", datasetId, e);
                }
            }
        }
    }

    private List<String> listDocumentIds(RAGFlowAdapter adapter, String datasetId) {
        List<String> documentIds = new ArrayList<>();
        int page = 1;
        while (page <= 1000) {
            DocumentDTO.ListReq req = DocumentDTO.ListReq.builder().page(page).pageSize(DOCUMENT_PAGE_SIZE).build();
            PageData<KnowledgeFilesDTO> pageData = adapter.getDocumentList(datasetId, req);
            if (pageData == null || pageData.getList() == null || pageData.getList().isEmpty()) {
                break;
            }
            for (KnowledgeFilesDTO document : pageData.getList()) {
                if (document != null && StringUtils.isNotBlank(document.getDocumentId())) {
                    documentIds.add(document.getDocumentId());
                }
            }
            if (documentIds.size() >= pageData.getTotal()) {
                break;
            }
            page++;
        }
        return documentIds;
    }

    private void reparse(RAGFlowAdapter adapter, String datasetId, List<String> documentIds) {
        if (documentIds == null || documentIds.isEmpty()) {
            return;
        }
        for (int start = 0; start < documentIds.size(); start += PARSE_BATCH_SIZE) {
            int end = Math.min(start + PARSE_BATCH_SIZE, documentIds.size());
            adapter.reparseDocuments(datasetId, documentIds.subList(start, end));
        }
    }

    private void saveLocalEmbedding(KnowledgeBaseEntity knowledgeBase, String embeddingModel) {
        if (StringUtils.isBlank(embeddingModel) || embeddingModel.equals(knowledgeBase.getEmbeddingModel())) {
            return;
        }
        KnowledgeBaseEntity update = new KnowledgeBaseEntity();
        update.setId(knowledgeBase.getId());
        update.setEmbeddingModel(embeddingModel);
        knowledgeBaseDao.updateById(update);
        knowledgeBase.setEmbeddingModel(embeddingModel);
    }
}
