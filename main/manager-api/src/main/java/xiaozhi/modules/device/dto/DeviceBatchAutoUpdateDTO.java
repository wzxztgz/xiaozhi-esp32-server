package xiaozhi.modules.device.dto;

import java.io.Serializable;
import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotEmpty;
import jakarta.validation.constraints.NotNull;
import lombok.Data;

@Data
@Schema(description = "批量修改设备自动升级开关请求")
public class DeviceBatchAutoUpdateDTO implements Serializable {
    private static final long serialVersionUID = 1L;

    @Schema(description = "设备ID列表")
    @NotEmpty(message = "设备ID列表不能为空")
    private List<String> deviceIds;

    @Schema(description = "自动更新开关(0关闭/1开启)")
    @NotNull(message = "自动更新开关不能为空")
    @Min(value = 0, message = "自动更新开关只能为0或1")
    @Max(value = 1, message = "自动更新开关只能为0或1")
    private Integer autoUpdate;
}
