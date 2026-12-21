package xiaozhi.common.user;

import java.io.Serializable;
import java.util.List;

import lombok.Data;

/**
 * 登录用户信息
 * Copyright (c) 人人开源 All rights reserved.
 * Website: https://www.renren.io
 */
@Data
public class UserDetail implements Serializable {
    private Long id;
    private String username;
    private Integer superAdmin;
    /**
     * 1：超级管理员 0：其他（附加角色见 roleTypes）
     */
    private Integer roleType;
    /**
     * 拥有的角色（不含基础的普通用户）：1 超级管理员 2 普通管理员 3 OTA管理员，权限取并集
     */
    private List<Integer> roleTypes;
    private String token;
    private Integer status;
    /**
     * 账号类型 0：普通账号 1：语音绑定账号
     */
    private Integer accountType;
    /**
     * 是否允许登录 0：禁止登录 1：允许登录
     */
    private Integer allowLogin;
    /**
     * 脱敏手机号（未绑定为 null）
     */
    private String maskedMobile;
    /**
     * 是否已绑定手机号
     */
    private Boolean mobileBound;
    /**
     * 是否开启OTA升级短信通知 0关闭 1开启
     */
    private Integer smsOtaEnabled;
    /**
     * 可一键绑定的注册手机号（仅当 username 为合法国际手机号时非空）
     */
    private String registrationMobile;
}