package xiaozhi.modules.sys.controller;

import java.util.Arrays;
import java.util.Map;

import org.apache.shiro.authz.annotation.Logical;
import org.apache.shiro.authz.annotation.RequiresPermissions;
import org.springframework.web.bind.annotation.DeleteMapping;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.PutMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import io.swagger.v3.oas.annotations.Operation;
import io.swagger.v3.oas.annotations.Parameter;
import io.swagger.v3.oas.annotations.Parameters;
import io.swagger.v3.oas.annotations.tags.Tag;
import lombok.AllArgsConstructor;
import xiaozhi.common.constant.Constant;
import xiaozhi.common.page.PageData;
import xiaozhi.common.utils.ExcludedAccounts;
import xiaozhi.common.utils.Result;
import xiaozhi.common.validator.ValidatorUtils;
import xiaozhi.modules.device.dto.DevicePageUserDTO;
import xiaozhi.modules.device.service.DeviceService;
import xiaozhi.modules.device.vo.UserShowDeviceListVO;
import xiaozhi.modules.sys.dto.AdminChangeRoleDTO;
import xiaozhi.modules.sys.dto.AdminCreateUserDTO;
import xiaozhi.modules.sys.dto.AdminPageUserDTO;
import xiaozhi.modules.sys.service.SysUserService;
import xiaozhi.modules.sys.vo.AdminPageUserVO;

/**
 * 管理员控制层
 *
 * @author zjy
 * @since 2025-3-25
 */
@AllArgsConstructor
@RestController
@RequestMapping("/admin")
@Tag(name = "管理员管理")
public class AdminController {
    private final SysUserService sysUserService;

    private final DeviceService deviceService;

    @GetMapping("/users")
    @Operation(summary = "分页查找用户")
    @RequiresPermissions(value = { "sys:role:superAdmin", "sys:role:otaAdmin" }, logical = Logical.OR)
    @Parameters({
            @Parameter(name = "username", description = "用户名", required = false),
            @Parameter(name = "mobile", description = "用户手机号码", required = false),
            @Parameter(name = "userIds", description = "逗号分隔的用户 ID", required = false),
            @Parameter(name = "accountType", description = "账号类型 0普通账号 1语音绑定账号", required = false),
            @Parameter(name = "allowLogin", description = "是否允许登录 0禁止 1允许", required = false),
            @Parameter(name = Constant.PAGE, description = "当前页码，从1开始", required = true),
            @Parameter(name = Constant.LIMIT, description = "每页显示记录数", required = true),
    })
    public Result<PageData<AdminPageUserVO>> pageUser(
            @Parameter(hidden = true) @RequestParam Map<String, Object> params) {
        AdminPageUserDTO dto = new AdminPageUserDTO();
        dto.setUsername((String) params.get("username"));
        dto.setMobile((String) params.get("mobile"));
        String userIds = ExcludedAccounts.normalize((String) params.get("userIds"));
        if (!userIds.isEmpty()) {
            dto.setUserIds(Arrays.stream(userIds.split(",")).map(Long::valueOf).toList());
        }
        dto.setAccountType(parseOptionalInt(params.get("accountType")));
        dto.setAllowLogin(parseOptionalInt(params.get("allowLogin")));
        dto.setLimit((String) params.get(Constant.LIMIT));
        dto.setPage((String) params.get(Constant.PAGE));
        ValidatorUtils.validateEntity(dto);
        PageData<AdminPageUserVO> page = sysUserService.page(dto);
        return new Result<PageData<AdminPageUserVO>>().ok(page);
    }

    @PostMapping("/users")
    @Operation(summary = "创建用户并指定角色")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<Void> create(@RequestBody AdminCreateUserDTO dto) {
        ValidatorUtils.validateEntity(dto);
        sysUserService.createByAdmin(dto.getUsername(), dto.getPassword(), dto.getRoleTypes());
        return new Result<>();
    }

    @PutMapping("/users/{id}")
    @Operation(summary = "重置密码")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<String> update(
            @PathVariable Long id) {
        String password = sysUserService.resetPassword(id);
        return new Result<String>().ok(password);
    }

    @PutMapping("/users/{id}/role")
    @Operation(summary = "修改用户角色")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<Void> changeRole(@PathVariable Long id, @RequestBody AdminChangeRoleDTO dto) {
        ValidatorUtils.validateEntity(dto);
        sysUserService.changeRole(id, dto.getRoleTypes());
        return new Result<>();
    }

    @DeleteMapping("/users/{id}")
    @Operation(summary = "用户删除")
    @RequiresPermissions("sys:role:superAdmin")
    public Result<Void> delete(@PathVariable Long id) {
        sysUserService.deleteById(id);
        return new Result<>();
    }

    @PutMapping("/users/changeStatus/{status}")
    @Operation(summary = "批量修改用户状态")
    @RequiresPermissions("sys:role:superAdmin")
    @Parameter(name = "status", description = "用户状态", required = true)
    public Result<Void> changeStatus(@PathVariable Integer status, @RequestBody String[] userIds) {
        sysUserService.changeStatus(status, userIds);
        return new Result<Void>();
    }

    @PutMapping("/users/changeAllowLogin/{allowLogin}")
    @Operation(summary = "批量修改用户登录权限")
    @RequiresPermissions("sys:role:superAdmin")
    @Parameter(name = "allowLogin", description = "是否允许登录 0禁止 1允许", required = true)
    public Result<Void> changeAllowLogin(@PathVariable Integer allowLogin, @RequestBody String[] userIds) {
        sysUserService.changeAllowLogin(allowLogin, userIds);
        return new Result<Void>();
    }

    private static Integer parseOptionalInt(Object raw) {
        if (raw == null) {
            return null;
        }
        String text = String.valueOf(raw).trim();
        if (text.isEmpty()) {
            return null;
        }
        try {
            return Integer.valueOf(text);
        } catch (NumberFormatException e) {
            return null;
        }
    }

    @GetMapping("/device/all")
    @Operation(summary = "分页查找设备")
    @RequiresPermissions("sys:role:superAdmin")
    @Parameters({
            @Parameter(name = "keywords", description = "设备关键词", required = false),
            @Parameter(name = Constant.PAGE, description = "当前页码，从1开始", required = true),
            @Parameter(name = Constant.LIMIT, description = "每页显示记录数", required = true),
    })
    public Result<PageData<UserShowDeviceListVO>> pageDevice(
            @Parameter(hidden = true) @RequestParam Map<String, Object> params) {
        DevicePageUserDTO dto = new DevicePageUserDTO();
        dto.setKeywords((String) params.get("keywords"));
        dto.setLimit((String) params.get(Constant.LIMIT));
        dto.setPage((String) params.get(Constant.PAGE));
        ValidatorUtils.validateEntity(dto);
        PageData<UserShowDeviceListVO> page = deviceService.page(dto);
        return new Result<PageData<UserShowDeviceListVO>>().ok(page);
    }
}
