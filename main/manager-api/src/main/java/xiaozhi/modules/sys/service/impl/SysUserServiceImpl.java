package xiaozhi.modules.sys.service.impl;

import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.commons.lang3.StringUtils;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Transactional;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.metadata.IPage;

import lombok.AllArgsConstructor;
import xiaozhi.common.constant.Constant;
import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.common.page.PageData;
import xiaozhi.common.service.impl.BaseServiceImpl;
import xiaozhi.common.user.UserDetail;
import xiaozhi.common.utils.ConvertUtils;
import xiaozhi.common.validator.ValidatorUtils;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.device.service.DeviceService;
import xiaozhi.modules.security.password.PasswordUtils;
import xiaozhi.modules.security.service.CaptchaService;
import xiaozhi.modules.security.user.SecurityUser;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.dto.AdminPageUserDTO;
import xiaozhi.modules.sys.dto.PasswordDTO;
import xiaozhi.modules.sys.dto.SysUserDTO;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.enums.UserRoleTypeEnum;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.service.SysUserService;
import xiaozhi.modules.sys.vo.AdminPageUserVO;

/**
 * 系统用户
 */
@AllArgsConstructor
@Service
public class SysUserServiceImpl extends BaseServiceImpl<SysUserDao, SysUserEntity> implements SysUserService {
    private final SysUserDao sysUserDao;

    private final DeviceService deviceService;

    private final AgentService agentService;

    private final SysParamsService sysParamsService;

    private final CaptchaService captchaService;

    @Override
    public SysUserDTO getByUsername(String username) {
        QueryWrapper<SysUserEntity> queryWrapper = new QueryWrapper<>();
        queryWrapper.eq("username", username);
        List<SysUserEntity> users = sysUserDao.selectList(queryWrapper);
        if (users == null || users.isEmpty()) {
            return null;
        }
        SysUserEntity entity = users.get(0);
        return ConvertUtils.sourceToTarget(entity, SysUserDTO.class);
    }

    @Override
    public SysUserDTO getByUserId(Long userId) {
        SysUserEntity sysUserEntity = sysUserDao.selectById(userId);

        return ConvertUtils.sourceToTarget(sysUserEntity, SysUserDTO.class);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void save(SysUserDTO dto) {
        SysUserEntity entity = ConvertUtils.sourceToTarget(dto, SysUserEntity.class);

        // 密码强度
        if (!isStrongPassword(entity.getPassword())) {
            throw new RenException(ErrorCode.PASSWORD_WEAK_ERROR);
        }

        // 密码加密
        String password = PasswordUtils.encode(entity.getPassword());
        entity.setPassword(password);

        // 保存用户
        Long userCount = getUserCount();
        if (userCount == 0) {
            entity.setSuperAdmin(SuperAdminEnum.YES.value());
            entity.setRoleType(UserRoleTypeEnum.SUPER_ADMIN.value());
        } else {
            entity.setSuperAdmin(SuperAdminEnum.NO.value());
            entity.setRoleType(UserRoleTypeEnum.USER.value());
        }
        entity.setStatus(1);
        entity.setSmsOtaEnabled(0);

        insert(entity);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void deleteById(Long id) {
        SysUserEntity user = baseDao.selectById(id);
        if (user != null && isSuperAdmin(user) && countSuperAdmins() <= 1) {
            throw new RenException(ErrorCode.CANNOT_DELETE_SUPER_ADMIN);
        }
        // 删除用户
        baseDao.deleteById(id);
        // 删除设备
        deviceService.deleteByUserId(id);
        // 删除智能体
        agentService.deleteAgentByUserId(id);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void changePassword(Long userId, PasswordDTO passwordDTO) {
        SysUserEntity sysUserEntity = sysUserDao.selectById(userId);

        if (null == sysUserEntity) {
            throw new RenException(ErrorCode.TOKEN_INVALID);
        }

        // 判断旧密码是否正确
        if (!PasswordUtils.matches(passwordDTO.getPassword(), sysUserEntity.getPassword())) {
            throw new RenException(ErrorCode.OLD_PASSWORD_ERROR);
        }

        // 新密码强度
        if (!isStrongPassword(passwordDTO.getNewPassword())) {
            throw new RenException(ErrorCode.PASSWORD_WEAK_ERROR);
        }

        // 密码加密
        String password = PasswordUtils.encode(passwordDTO.getNewPassword());
        sysUserEntity.setPassword(password);

        updateById(sysUserEntity);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void changePasswordDirectly(Long userId, String password) {
        // 新密码强度
        if (!isStrongPassword(password)) {
            throw new RenException(ErrorCode.PASSWORD_WEAK_ERROR);
        }
        SysUserEntity sysUserEntity = new SysUserEntity();
        sysUserEntity.setId(userId);
        sysUserEntity.setPassword(PasswordUtils.encode(password));
        updateById(sysUserEntity);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public String resetPassword(Long userId) {
        String password = generatePassword();
        changePasswordDirectly(userId, password);
        return password;
    }

    private Long getUserCount() {
        QueryWrapper<SysUserEntity> queryWrapper = new QueryWrapper<>();
        return baseDao.selectCount(queryWrapper);
    }

    @Override
    public PageData<AdminPageUserVO> page(AdminPageUserDTO dto) {
        Map<String, Object> params = new HashMap<String, Object>();
        params.put(Constant.PAGE, dto.getPage());
        params.put(Constant.LIMIT, dto.getLimit());
        QueryWrapper<SysUserEntity> queryWrapper = new QueryWrapper<SysUserEntity>()
                .like(StringUtils.isNotBlank(dto.getUsername()), "username", dto.getUsername())
                .like(StringUtils.isNotBlank(dto.getMobile()), "mobile", dto.getMobile());
        IPage<SysUserEntity> page = baseDao.selectPage(
                getPage(params, "id", true),
                queryWrapper);
        // 循环处理page获取回来的数据，返回需要的字段
        List<AdminPageUserVO> list = page.getRecords().stream().map(user -> {
            AdminPageUserVO adminPageUserVO = new AdminPageUserVO();
            adminPageUserVO.setUserid(user.getId().toString());
            adminPageUserVO.setUsername(user.getUsername());
            adminPageUserVO.setMobile(user.getMobile());
            adminPageUserVO.setSmsOtaEnabled(user.getSmsOtaEnabled() == null ? 0 : user.getSmsOtaEnabled());
            String deviceCount = deviceService.selectCountByUserId(user.getId()).toString();
            adminPageUserVO.setDeviceCount(deviceCount);
            adminPageUserVO.setStatus(user.getStatus());
            adminPageUserVO.setCreateDate(user.getCreateDate());
            adminPageUserVO.setRoleType(resolveRoleType(user));
            return adminPageUserVO;
        }).toList();
        return new PageData<>(list, page.getTotal());
    }

    private boolean isStrongPassword(String password) {
        // 弱密码的正则表达式
        String weakPasswordRegex = "^(?=.*[0-9])(?=.*[a-z])(?=.*[A-Z]).+$";
        Pattern pattern = Pattern.compile(weakPasswordRegex);
        Matcher matcher = pattern.matcher(password);
        return matcher.matches();
    }

    private static final String CHARACTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789!@#$%^&*()";
    private static final Random random = new Random();

    /**
     * 生成随机密码
     * 
     * @return 随机生成的密码
     */
    private String generatePassword() {
        StringBuilder password = new StringBuilder();

        // 确保包含至少一个数字
        password.append("0123456789".charAt(random.nextInt(10)));
        // 确保包含至少一个小写字母
        password.append("abcdefghijklmnopqrstuvwxyz".charAt(random.nextInt(26)));
        // 确保包含至少一个大写字母
        password.append("ABCDEFGHIJKLMNOPQRSTUVWXYZ".charAt(random.nextInt(26)));
        // 确保包含至少一个特殊符号
        password.append("!@#$%^&*()".charAt(random.nextInt(10)));

        // 生成剩余的8个字符
        for (int i = 4; i < 12; i++) {
            password.append(CHARACTERS.charAt(random.nextInt(CHARACTERS.length())));
        }

        // 打乱密码中字符的顺序
        char[] passwordChars = password.toString().toCharArray();
        for (int i = 0; i < passwordChars.length; i++) {
            int randomIndex = random.nextInt(passwordChars.length);
            char temp = passwordChars[i];
            passwordChars[i] = passwordChars[randomIndex];
            passwordChars[randomIndex] = temp;
        }

        return new String(passwordChars);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void changeStatus(Integer status, String[] userIds) {
        if (status != null && status == 0 && userIds != null && userIds.length > 0) {
            int disablingSuperAdmins = 0;
            for (String userId : userIds) {
                SysUserEntity user = baseDao.selectById(Long.parseLong(userId));
                if (user != null && isSuperAdmin(user)) {
                    disablingSuperAdmins++;
                }
            }
            if (countSuperAdmins() - disablingSuperAdmins < 1) {
                throw new RenException(ErrorCode.CANNOT_DISABLE_SUPER_ADMIN);
            }
        }
        for (String userId : userIds) {
            SysUserEntity entity = new SysUserEntity();
            entity.setId(Long.parseLong(userId));
            entity.setStatus(status);
            updateById(entity);
        }
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void changeRole(Long userId, Integer roleType) {
        if (!UserRoleTypeEnum.isValid(roleType)) {
            throw new RenException(ErrorCode.INVALID_ROLE_TYPE);
        }
        SysUserEntity user = sysUserDao.selectById(userId);
        if (user == null) {
            throw new RenException(ErrorCode.RESOURCE_NOT_FOUND);
        }
        Integer currentRole = resolveRoleType(user);
        if (currentRole.equals(roleType)) {
            return;
        }
        Long operatorId = SecurityUser.getUserId();
        if (operatorId != null && operatorId.equals(userId)) {
            throw new RenException(ErrorCode.CANNOT_CHANGE_OWN_ROLE);
        }
        // 调用方本身已是超级管理员，再指定一位就会出现第二个
        if (roleType == UserRoleTypeEnum.SUPER_ADMIN.value()) {
            throw new RenException(ErrorCode.SECOND_SUPER_ADMIN);
        }
        if (isSuperAdmin(user) && countSuperAdmins() <= 1) {
            throw new RenException(ErrorCode.LAST_SUPER_ADMIN);
        }
        SysUserEntity update = new SysUserEntity();
        update.setId(userId);
        update.setRoleType(roleType);
        update.setSuperAdmin(SuperAdminEnum.NO.value());
        updateById(update);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void createByAdmin(String username, String password, Integer roleType) {
        if (!UserRoleTypeEnum.isValid(roleType)) {
            throw new RenException(ErrorCode.INVALID_ROLE_TYPE);
        }
        if (roleType == UserRoleTypeEnum.SUPER_ADMIN.value()) {
            throw new RenException(ErrorCode.SECOND_SUPER_ADMIN);
        }
        String name = StringUtils.trimToEmpty(username);
        if (StringUtils.isBlank(name) || name.length() > 50) {
            throw new RenException(ErrorCode.NOT_NULL);
        }
        if (getByUsername(name) != null) {
            throw new RenException(ErrorCode.PHONE_ALREADY_REGISTERED);
        }
        if (!isStrongPassword(password)) {
            throw new RenException(ErrorCode.PASSWORD_WEAK_ERROR);
        }
        SysUserEntity entity = new SysUserEntity();
        entity.setUsername(name);
        entity.setPassword(PasswordUtils.encode(password));
        entity.setStatus(1);
        entity.setSmsOtaEnabled(0);
        entity.setRoleType(roleType);
        entity.setSuperAdmin(SuperAdminEnum.NO.value());
        insert(entity);
    }

    @Override
    public String assertMobileAvailable(Long excludeUserId, String mobile) {
        String normalized = StringUtils.trimToEmpty(mobile);
        if (!ValidatorUtils.isValidPhone(normalized)) {
            throw new RenException(ErrorCode.PHONE_FORMAT_ERROR);
        }
        QueryWrapper<SysUserEntity> wrapper = new QueryWrapper<SysUserEntity>()
                .eq("mobile", normalized);
        if (excludeUserId != null) {
            wrapper.ne("id", excludeUserId);
        }
        Long count = sysUserDao.selectCount(wrapper);
        if (count != null && count > 0) {
            throw new RenException(ErrorCode.MOBILE_ALREADY_BOUND);
        }
        return normalized;
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void bindMobile(Long userId, String mobile, String code) {
        if (userId == null) {
            throw new RenException(ErrorCode.USER_NOT_LOGIN);
        }
        SysUserEntity user = sysUserDao.selectById(userId);
        if (user == null) {
            throw new RenException(ErrorCode.TOKEN_INVALID);
        }
        String normalized = assertMobileAvailable(userId, mobile);
        if (StringUtils.isBlank(code) || !captchaService.validateSMSValidateCode(normalized, code.trim(), true)) {
            throw new RenException(ErrorCode.SMS_CODE_ERROR);
        }
        SysUserEntity update = new SysUserEntity();
        update.setId(userId);
        update.setMobile(normalized);
        sysUserDao.updateById(update);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void bindRegistrationMobile(Long userId, String code) {
        if (userId == null) {
            throw new RenException(ErrorCode.USER_NOT_LOGIN);
        }
        SysUserEntity user = sysUserDao.selectById(userId);
        if (user == null) {
            throw new RenException(ErrorCode.TOKEN_INVALID);
        }
        String registrationMobile = extractRegistrationMobile(user.getUsername());
        if (registrationMobile == null) {
            throw new RenException(ErrorCode.USERNAME_NOT_MOBILE);
        }
        bindMobile(userId, registrationMobile, code);
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void updateSmsOtaEnabled(Long userId, Integer enabled) {
        if (userId == null) {
            throw new RenException(ErrorCode.USER_NOT_LOGIN);
        }
        if (enabled == null || (enabled != 0 && enabled != 1)) {
            throw new RenException(ErrorCode.PARAMS_GET_ERROR);
        }
        SysUserEntity user = sysUserDao.selectById(userId);
        if (user == null) {
            throw new RenException(ErrorCode.TOKEN_INVALID);
        }
        if (enabled == 1 && StringUtils.isBlank(user.getMobile())) {
            throw new RenException(ErrorCode.SMS_OTA_REQUIRES_MOBILE);
        }
        SysUserEntity update = new SysUserEntity();
        update.setId(userId);
        update.setSmsOtaEnabled(enabled);
        sysUserDao.updateById(update);
    }

    @Override
    public UserDetail getCurrentUserDetail(Long userId, String token) {
        if (userId == null) {
            throw new RenException(ErrorCode.USER_NOT_LOGIN);
        }
        SysUserEntity user = sysUserDao.selectById(userId);
        if (user == null) {
            throw new RenException(ErrorCode.TOKEN_INVALID);
        }
        UserDetail detail = ConvertUtils.sourceToTarget(user, UserDetail.class);
        populateUserMobileState(user, detail);
        detail.setToken(token);
        return detail;
    }

    public static void populateUserMobileState(SysUserEntity entity, UserDetail detail) {
        if (entity == null || detail == null) {
            return;
        }
        boolean bound = StringUtils.isNotBlank(entity.getMobile());
        detail.setMobileBound(bound);
        detail.setMaskedMobile(bound ? maskMobile(entity.getMobile()) : null);
        detail.setSmsOtaEnabled(bound && Integer.valueOf(1).equals(entity.getSmsOtaEnabled()) ? 1 : 0);
        detail.setRegistrationMobile(extractRegistrationMobile(entity.getUsername()));
    }

    public static String extractRegistrationMobile(String username) {
        String trimmed = StringUtils.trimToEmpty(username);
        if (ValidatorUtils.isValidPhone(trimmed)) {
            return trimmed;
        }
        return null;
    }

    public static String maskMobile(String mobile) {
        String trimmed = StringUtils.trimToEmpty(mobile);
        if (StringUtils.isBlank(trimmed)) {
            return null;
        }
        int len = trimmed.length();
        if (len > 8) {
            return trimmed.substring(0, len - 8) + "****" + trimmed.substring(len - 4);
        }
        if (len > 4) {
            return trimmed.substring(0, 1) + "****" + trimmed.substring(len - 2);
        }
        return "****";
    }

    private long countSuperAdmins() {
        Long count = baseDao.selectCount(new QueryWrapper<SysUserEntity>()
                .eq("super_admin", SuperAdminEnum.YES.value())
                .or()
                .eq("role_type", UserRoleTypeEnum.SUPER_ADMIN.value()));
        return count == null ? 0 : count;
    }

    private boolean isSuperAdmin(SysUserEntity user) {
        if (user.getSuperAdmin() != null && user.getSuperAdmin() == SuperAdminEnum.YES.value()) {
            return true;
        }
        return user.getRoleType() != null && user.getRoleType() == UserRoleTypeEnum.SUPER_ADMIN.value();
    }

    private Integer resolveRoleType(SysUserEntity user) {
        if (user.getRoleType() != null) {
            return user.getRoleType();
        }
        if (user.getSuperAdmin() != null && user.getSuperAdmin() == SuperAdminEnum.YES.value()) {
            return UserRoleTypeEnum.SUPER_ADMIN.value();
        }
        return UserRoleTypeEnum.USER.value();
    }

    @Override
    public boolean getAllowUserRegister() {
        String allowUserRegister = sysParamsService.getValue(Constant.SERVER_ALLOW_USER_REGISTER, true);
        if (allowUserRegister.equals("true")) {
            return true;
        }
        Long userCount = baseDao.selectCount(new QueryWrapper<SysUserEntity>());
        if (userCount == 0) {
            return true;
        }
        return false;
    }
}
