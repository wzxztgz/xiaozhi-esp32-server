package xiaozhi.modules.device.service;

import java.util.Map;

import xiaozhi.common.page.PageData;
import xiaozhi.modules.device.dto.OtaReleaseCreateDTO;
import xiaozhi.modules.device.dto.OtaReleasePublishDTO;
import xiaozhi.modules.device.dto.OtaReleaseUpdateDTO;
import xiaozhi.modules.device.entity.OtaReleaseEntity;
import xiaozhi.modules.device.vo.OtaReleaseProgressVO;
import xiaozhi.modules.device.vo.OtaReleaseVO;
import xiaozhi.modules.device.vo.OtaUpstreamSyncResultVO;

public interface OtaReleaseService {

    PageData<OtaReleaseVO> page(Map<String, Object> params);

    OtaReleaseVO getDetail(String id);

    OtaReleaseEntity getById(String id);

    OtaReleaseVO createDraftFromUpload(OtaReleaseCreateDTO dto);

    OtaReleaseVO updateDraft(String id, OtaReleaseUpdateDTO dto);

    OtaUpstreamSyncResultVO syncFromUpstream();

    OtaReleaseVO publish(String id, OtaReleasePublishDTO dto);

    OtaReleaseVO pause(String id);

    OtaReleaseVO end(String id);

    OtaReleaseEntity findActiveReleaseForDevice(String type, Long userId);

    OtaReleaseProgressVO getProgress(String releaseId);
}
