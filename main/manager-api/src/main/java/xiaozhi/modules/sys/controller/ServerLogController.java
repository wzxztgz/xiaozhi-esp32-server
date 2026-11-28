package xiaozhi.modules.sys.controller;

import org.apache.shiro.authz.annotation.RequiresPermissions;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.AllArgsConstructor;
import xiaozhi.common.utils.Result;
import xiaozhi.modules.sys.service.ServerLogService;
import xiaozhi.modules.sys.vo.ServerLogPageVO;

/**
 * 查询 xiaozhi-server 日志。超级管理员和普通管理员可访问。
 */
@AllArgsConstructor
@RestController
@RequestMapping("/admin/server-log")
@Tag(name = "服务端日志")
public class ServerLogController {
    private final ServerLogService serverLogService;

    @GetMapping
    @Operation(summary = "按日期和关键字查询服务端日志")
    @RequiresPermissions("sys:role:logView")
    public Result<ServerLogPageVO> query(
            @RequestParam String startDate,
            @RequestParam String endDate,
            @RequestParam(required = false) String keyword,
            @RequestParam(required = false) String deviceId,
            @RequestParam(defaultValue = "1") Integer page,
            @RequestParam(defaultValue = "100") Integer limit,
            @RequestParam(defaultValue = "desc") String order,
            @RequestParam(required = false) String after,
            @RequestParam(required = false) String before) {
        ServerLogPageVO pageData = serverLogService.query(startDate, endDate, keyword, page, limit, order, after, before, deviceId);
        return new Result<ServerLogPageVO>().ok(pageData);
    }
}
