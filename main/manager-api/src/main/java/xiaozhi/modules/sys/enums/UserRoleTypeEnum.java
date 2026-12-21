package xiaozhi.modules.sys.enums;

import java.util.Collection;
import java.util.List;
import java.util.Set;
import java.util.TreeSet;

/**
 * 固定用户角色。普通用户是所有人的基础能力；普通管理员、OTA管理员是附加角色，
 * 一个用户可同时拥有多个附加角色，权限取并集。超级管理员全系统唯一，拥有全部权限。
 */
public enum UserRoleTypeEnum {
    USER(0, null),
    SUPER_ADMIN(1, "sys:role:superAdmin"),
    ADMIN(2, "sys:role:logView"),
    OTA_ADMIN(3, "sys:role:otaAdmin");

    private final int value;
    /**
     * 该角色在普通用户之上额外授予的权限
     */
    private final String permission;

    UserRoleTypeEnum(int value, String permission) {
        this.value = value;
        this.permission = permission;
    }

    public int value() {
        return this.value;
    }

    public String permission() {
        return this.permission;
    }

    public static UserRoleTypeEnum of(Integer value) {
        if (value == null) {
            return null;
        }
        for (UserRoleTypeEnum role : values()) {
            if (role.value == value) {
                return role;
            }
        }
        return null;
    }

    public static boolean isValid(Integer value) {
        return of(value) != null;
    }

    /**
     * 可由超级管理员分配、写入 sys_user_role 的附加角色
     */
    public static boolean isAssignable(Integer value) {
        UserRoleTypeEnum role = of(value);
        return role == ADMIN || role == OTA_ADMIN;
    }

    /**
     * 去掉普通用户（基础角色，无需存储）后去重排序
     */
    public static List<Integer> normalize(Collection<Integer> roleTypes) {
        Set<Integer> result = new TreeSet<>();
        if (roleTypes != null) {
            for (Integer roleType : roleTypes) {
                if (roleType != null && roleType != USER.value) {
                    result.add(roleType);
                }
            }
        }
        return List.copyOf(result);
    }
}
