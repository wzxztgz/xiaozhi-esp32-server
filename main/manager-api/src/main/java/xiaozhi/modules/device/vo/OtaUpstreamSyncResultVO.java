package xiaozhi.modules.device.vo;

import java.io.Serializable;
import java.util.ArrayList;
import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

@Data
@Schema(description = "上游固件同步结果")
public class OtaUpstreamSyncResultVO implements Serializable {
    private static final long serialVersionUID = 1L;

    @Schema(description = "新生成草稿数量")
    private int syncedCount;

    @Schema(description = "跳过数量（已存在或版本未高于当前投放版本）")
    private int skippedCount;

    @Schema(description = "失败数量（下载或校验失败）")
    private int failedCount;

    @Schema(description = "详情信息")
    private List<String> messages = new ArrayList<>();
}
