package xiaozhi.modules.sys.vo;

import java.util.List;

import io.swagger.v3.oas.annotations.media.Schema;
import lombok.Data;

/**
 * 服务端日志分页结果。total 是本次保留的命中条数，超出上限时 truncated 为 true。
 */
@Data
@Schema(description = "服务端日志分页")
public class ServerLogPageVO {

    @Schema(description = "日志原文，时间倒序")
    private List<String> list;

    @Schema(description = "保留的命中条数")
    private int total;

    @Schema(description = "命中超过上限，只保留最新的一部分")
    private boolean truncated;
}
