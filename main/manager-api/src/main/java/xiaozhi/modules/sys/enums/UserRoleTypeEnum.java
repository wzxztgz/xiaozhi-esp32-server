package xiaozhi.modules.sys.enums;

/**
 * 固定用户角色。普通管理员只比普通用户多日志查询。
 */
public enum UserRoleTypeEnum {
    USER(0),
    SUPER_ADMIN(1),
    ADMIN(2);

    private final int value;

    UserRoleTypeEnum(int value) {
        this.value = value;
    }

    public int value() {
        return this.value;
    }

    public static boolean isValid(Integer value) {
        return value != null && (value == USER.value || value == SUPER_ADMIN.value || value == ADMIN.value);
    }
}
