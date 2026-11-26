package xiaozhi.modules.device.vo;

import java.io.Serializable;
import java.util.Date;
import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

@Data
@Schema(description = "OTA固件发布单视图")
public class OtaReleaseVO implements Serializable {
    private static final long serialVersionUID = 1L;

    private String id;
    private String releaseName;
    private String type;
    private String version;
    private String firmwarePath;
    private Long size;
    private String sha256;
    private String source;
    private String sourceUrl;
    private String status;
    private String audienceType;
    private List<Long> targetUserIds;
    private String remark;
    private Date publishedAt;
    private Date createDate;
    private Date updateDate;
}
