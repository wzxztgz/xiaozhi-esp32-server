package xiaozhi.modules.sys.enums;

/**
 * 账号来源类型。
 */
public enum UserAccountTypeEnum {
    /** 普通账号（注册或后台手动创建） */
    NORMAL(0),
    /** 语音绑定动态创建的账号 */
    VOICE_BIND(1);

    private final int value;

    UserAccountTypeEnum(int value) {
        this.value = value;
    }

    public int value() {
        return this.value;
    }

    public static boolean isValid(Integer value) {
        return value != null && (value == NORMAL.value || value == VOICE_BIND.value);
    }
}
