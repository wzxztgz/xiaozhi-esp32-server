package xiaozhi.modules.device.entity;

import java.util.Date;

import com.baomidou.mybatisplus.annotation.FieldFill;
import com.baomidou.mybatisplus.annotation.IdType;
import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableId;
import com.baomidou.mybatisplus.annotation.TableName;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;
import lombok.EqualsAndHashCode;

@Data
@EqualsAndHashCode(callSuper = false)
@TableName("ai_ota_release")
@Schema(description = "OTA固件发布单")
public class OtaReleaseEntity {

    public static final String STATUS_DRAFT = "draft";
    public static final String STATUS_PUBLISHED = "published";
    public static final String STATUS_PAUSED = "paused";
    public static final String STATUS_ENDED = "ended";

    public static final String AUDIENCE_ALL = "all";
    public static final String AUDIENCE_USERS = "users";

    public static final String SOURCE_UPSTREAM = "upstream";
    public static final String SOURCE_UPLOAD = "upload";

    @TableId(type = IdType.ASSIGN_UUID)
    @Schema(description = "发布单ID")
    private String id;

    @Schema(description = "发布名称")
    private String releaseName;

    @Schema(description = "固件类型/板型")
    private String type;

    @Schema(description = "版本号")
    private String version;

    @Schema(description = "本地固件路径")
    private String firmwarePath;

    @Schema(description = "文件大小(字节)")
    private Long size;

    @Schema(description = "文件SHA-256")
    private String sha256;

    @Schema(description = "入库来源: upstream/upload")
    private String source;

    @Schema(description = "上游文件URL")
    private String sourceUrl;

    @Schema(description = "状态: draft/published/paused/ended")
    private String status;

    @Schema(description = "受众类型: all/users")
    private String audienceType;

    @Schema(description = "备注/说明")
    private String remark;

    @Schema(description = "投放时间")
    private Date publishedAt;

    @Schema(description = "创建者")
    @TableField(fill = FieldFill.INSERT)
    private Long creator;

    @Schema(description = "创建时间")
    @TableField(fill = FieldFill.INSERT)
    private Date createDate;

    @Schema(description = "更新者")
    @TableField(fill = FieldFill.UPDATE)
    private Long updater;

    @Schema(description = "更新时间")
    @TableField(fill = FieldFill.UPDATE)
    private Date updateDate;
}
