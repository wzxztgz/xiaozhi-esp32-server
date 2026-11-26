package xiaozhi.modules.sys.service;

import xiaozhi.common.page.PageData;
import xiaozhi.common.service.BaseService;
import xiaozhi.common.user.UserDetail;
import xiaozhi.modules.sys.dto.AdminPageUserDTO;
import xiaozhi.modules.sys.dto.PasswordDTO;
import xiaozhi.modules.sys.dto.SysUserDTO;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.vo.AdminPageUserVO;

/**
 * 系统用户
 */
public interface SysUserService extends BaseService<SysUserEntity> {

    SysUserDTO getByUsername(String username);

    SysUserDTO getByUserId(Long userId);

    void save(SysUserDTO dto);

    /**
     * 删除指定用户，且有关联的数据设备和智能体
     * 
     * @param ids
     */
    void deleteById(Long ids);

    /**
     * 验证是否允许修改密码更改
     * 
     * @param userId      用户id
     * @param passwordDTO 验证密码的参数
     */
    void changePassword(Long userId, PasswordDTO passwordDTO);

    /**
     * 直接修改密码，不需要验证
     * 
     * @param userId   用户id
     * @param password 密码
     */
    void changePasswordDirectly(Long userId, String password);

    /**
     * 重置密码
     * 
     * @param userId 用户id
     * @return 随机生成符合规范的密码
     */
    String resetPassword(Long userId);

    /**
     * 管理员分页用户信息
     * 
     * @param dto 分页查找参数
     * @return 用户列表分页数据
     */
    PageData<AdminPageUserVO> page(AdminPageUserDTO dto);

    /**
     * 批量修改用户状态
     * 
     * @param status  用户状态
     * @param userIds 用户ID数组
     */
    void changeStatus(Integer status, String[] userIds);

    /**
     * 获取是否允许用户注册
     * 
     * @return 是否允许用户注册
     */
    boolean getAllowUserRegister();

    /**
     * 修改用户角色，并同步 super_admin。不能取消最后一位超级管理员。
     *
     * @param userId   用户id
     * @param roleType 0 普通用户，1 超级管理员，2 普通管理员
     */
    void changeRole(Long userId, Integer roleType);

    /**
     * 超级管理员创建用户，并指定角色。
     *
     * @param username 用户名
     * @param password 明文密码
     * @param roleType 0 普通用户，1 超级管理员，2 普通管理员
     */
    void createByAdmin(String username, String password, Integer roleType);

    /**
     * 校验手机号格式并确认未被其他账号绑定。
     */
    String assertMobileAvailable(Long excludeUserId, String mobile);

    /**
     * 验证短信验证码后为账号绑定/换绑手机号，不改变 sms_ota_enabled 开关状态。
     */
    void bindMobile(Long userId, String mobile, String code);

    /**
     * 使用注册用户名中的手机号绑定（用户名必须为合法手机号且通过短信验证）。
     */
    void bindRegistrationMobile(Long userId, String code);

    /**
     * 设置账号 OTA 升级短信开关（0 关闭 / 1 开启）。未绑定手机号时不允许开启。
     */
    void updateSmsOtaEnabled(Long userId, Integer enabled);

    /**
     * 查询当前用户最新脱敏详情（包含绑定状态和 OTA 短信开关）。
     */
    UserDetail getCurrentUserDetail(Long userId, String token);
}
