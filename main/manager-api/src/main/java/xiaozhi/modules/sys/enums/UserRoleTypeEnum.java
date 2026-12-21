package xiaozhi.modules.sys.enums;

/**
 * 固定用户角色。普通管理员只比普通用户多日志查询；OTA管理员只比普通用户多 OTA 固件管理。
 */
public enum UserRoleTypeEnum {
    USER(0),
    SUPER_ADMIN(1),
    ADMIN(2),
    OTA_ADMIN(3);

    private final int value;

    UserRoleTypeEnum(int value) {
        this.value = value;
    }

    public int value() {
        return this.value;
    }

    public static boolean isValid(Integer value) {
        if (value == null) {
            return false;
        }
        for (UserRoleTypeEnum role : values()) {
            if (role.value == value) {
                return true;
            }
        }
        return false;
    }
}
