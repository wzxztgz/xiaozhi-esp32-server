package xiaozhi.modules.sys.entity;

import java.util.Date;

import com.baomidou.mybatisplus.annotation.FieldFill;
import com.baomidou.mybatisplus.annotation.TableField;
import com.baomidou.mybatisplus.annotation.TableName;

import lombok.Data;
import lombok.EqualsAndHashCode;
import xiaozhi.common.entity.BaseEntity;

/**
 * 系统用户
 */
@Data
@EqualsAndHashCode(callSuper = false)
@TableName("sys_user")
public class SysUserEntity extends BaseEntity {
    /**
     * 用户名
     */
    private String username;
    /**
     * 绑定手机号
     */
    private String mobile;
    /**
     * 是否开启OTA升级短信通知 0：关闭 1：开启（默认关闭）
     */
    private Integer smsOtaEnabled;
    /**
     * 密码
     */
    private String password;
    /**
     * 超级管理员 0：否 1：是。仅 roleType=1 时为 1。
     */
    private Integer superAdmin;
    /**
     * 角色 0：普通用户 1：超级管理员 2：普通管理员 3：OTA管理员
     */
    private Integer roleType;
    /**
     * 账号类型 0：普通账号 1：语音绑定账号
     */
    private Integer accountType;
    /**
     * 是否允许登录 0：禁止登录 1：允许登录（独立于 status 账号总开关）
     */
    private Integer allowLogin;
    /**
     * 状态 0：停用 1：正常
     */
    private Integer status;
    /**
     * 更新者
     */
    @TableField(fill = FieldFill.INSERT_UPDATE)
    private Long updater;
    /**
     * 更新时间
     */
    @TableField(fill = FieldFill.INSERT_UPDATE)
    private Date updateDate;

}