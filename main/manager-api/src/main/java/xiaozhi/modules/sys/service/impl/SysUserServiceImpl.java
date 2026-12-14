package xiaozhi.modules.sys.service.impl;

import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Random;
import java.util.Set;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import org.apache.commons.lang3.StringUtils;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.TransactionDefinition;
import org.springframework.transaction.annotation.Transactional;
import org.springframework.transaction.support.TransactionTemplate;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.core.metadata.IPage;

import cn.hutool.core.date.DateUtil;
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
import xiaozhi.modules.security.dao.SysUserTokenDao;
import xiaozhi.modules.security.password.PasswordUtils;
import xiaozhi.modules.security.service.CaptchaService;
import xiaozhi.modules.security.user.SecurityUser;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.dto.AdminPageUserDTO;
import xiaozhi.modules.sys.dto.PasswordDTO;
import xiaozhi.modules.sys.dto.SysUserDTO;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.enums.UserAccountTypeEnum;
import xiaozhi.modules.sys.enums.UserRoleTypeEnum;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.service.SysUserService;
import xiaozhi.modules.sys.vo.AdminPageUserVO;

/**
 * 系统用户
 */
@Service
public class SysUserServiceImpl extends BaseServiceImpl<SysUserDao, SysUserEntity> implements SysUserService {
    private static final Pattern CN_MOBILE_11 = Pattern.compile("^1\\d{10}$");
    private static final String CN_COUNTRY_CODE = "+86";

    private final SysUserDao sysUserDao;

    private final DeviceService deviceService;

    private final AgentService agentService;

    private final SysParamsService sysParamsService;

    private final CaptchaService captchaService;

    private final SysUserTokenDao sysUserTokenDao;

    private final PlatformTransactionManager transactionManager;

    @Autowired
    public SysUserServiceImpl(SysUserDao sysUserDao,
            DeviceService deviceService,
            AgentService agentService,
            SysParamsService sysParamsService,
            CaptchaService captchaService,
            SysUserTokenDao sysUserTokenDao,
            PlatformTransactionManager transactionManager) {
        this.sysUserDao = sysUserDao;
        this.deviceService = deviceService;
        this.agentService = agentService;
        this.sysParamsService = sysParamsService;
        this.captchaService = captchaService;
        this.sysUserTokenDao = sysUserTokenDao;
        this.transactionManager = transactionManager;
    }

    public SysUserServiceImpl(SysUserDao sysUserDao,
            DeviceService deviceService,
            AgentService agentService,
            SysParamsService sysParamsService,
            CaptchaService captchaService) {
        this(sysUserDao, deviceService, agentService, sysParamsService, captchaService, null, null);
    }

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
    public SysUserDTO getByMobile(String mobile) {
        List<String> candidates = mobileCandidates(mobile);
        if (candidates.isEmpty()) {
            return null;
        }
        QueryWrapper<SysUserEntity> queryWrapper = new QueryWrapper<>();
        queryWrapper.in("mobile", candidates).orderByAsc("id");
        List<SysUserEntity> users = sysUserDao.selectList(queryWrapper);
        if (users == null || users.isEmpty()) {
            return null;
        }
        return ConvertUtils.sourceToTarget(users.get(0), SysUserDTO.class);
    }

    @Override
    public SysUserDTO getByLoginIdentifier(String identifier) {
        String trimmed = StringUtils.trimToEmpty(identifier);
        if (StringUtils.isBlank(trimmed)) {
            return null;
        }
        SysUserDTO byUsername = getByUsername(trimmed);
        if (byUsername != null) {
            return byUsername;
        }
        List<String> candidates = mobileCandidates(trimmed);
        if (candidates.isEmpty()) {
            return null;
        }
        SysUserDTO byMobile = getByMobile(trimmed);
        if (byMobile != null) {
            return byMobile;
        }
        QueryWrapper<SysUserEntity> wrapper = new QueryWrapper<>();
        wrapper.in("username", candidates).orderByAsc("id");
        List<SysUserEntity> users = sysUserDao.selectList(wrapper);
        if (users == null || users.isEmpty()) {
            return null;
        }
        return ConvertUtils.sourceToTarget(users.get(0), SysUserDTO.class);
    }

    @Override
    public SysUserDTO getByUserId(Long userId) {
        SysUserEntity sysUserEntity = sysUserDao.selectById(userId);

        return ConvertUtils.sourceToTarget(sysUserEntity, SysUserDTO.class);
    }

    @Override
    public SysUserEntity findOrCreateVoiceBindUser(String rawPhone, boolean checkAccountEnabled) {
        String intlMobile = normalizeToIntlMobile(rawPhone);
        if (intlMobile == null) {
            throw new RenException(ErrorCode.PHONE_FORMAT_ERROR);
        }
        List<String> candidates = mobileCandidates(intlMobile);
        SysUserEntity existing = findExistingUserByPhone(candidates, intlMobile);
        if (existing != null) {
            if (checkAccountEnabled && Integer.valueOf(0).equals(existing.getStatus())) {
                throw new RenException(ErrorCode.ACCOUNT_LOCK);
            }
            return existing;
        }
        String local11 = extractLocalChinaMobile(intlMobile);
        String preferredUsername = local11 != null ? local11 : intlMobile;
        try {
            return createVoiceBindUserInNewTx(preferredUsername, intlMobile);
        } catch (DuplicateKeyException e) {
            SysUserEntity concurrent = findExistingUserByPhone(candidates, intlMobile);
            if (concurrent != null) {
                if (checkAccountEnabled && Integer.valueOf(0).equals(concurrent.getStatus())) {
                    throw new RenException(ErrorCode.ACCOUNT_LOCK);
                }
                return concurrent;
            }
            throw e;
        }
    }

    private SysUserEntity findExistingUserByPhone(List<String> candidates, String intlMobile) {
        if (candidates == null || candidates.isEmpty()) {
            return null;
        }
        QueryWrapper<SysUserEntity> mobileQuery = new QueryWrapper<>();
        mobileQuery.in("mobile", candidates).orderByAsc("id");
        List<SysUserEntity> byMobile = sysUserDao.selectList(mobileQuery);
        if (byMobile != null && !byMobile.isEmpty()) {
            return byMobile.get(0);
        }
        QueryWrapper<SysUserEntity> usernameQuery = new QueryWrapper<>();
        usernameQuery.in("username", candidates).orderByAsc("id");
        List<SysUserEntity> byUsername = sysUserDao.selectList(usernameQuery);
        if (byUsername != null && !byUsername.isEmpty()) {
            SysUserEntity matched = byUsername.get(0);
            if (StringUtils.isBlank(matched.getMobile())) {
                SysUserEntity update = new SysUserEntity();
                update.setId(matched.getId());
                update.setMobile(intlMobile);
                sysUserDao.updateById(update);
                matched.setMobile(intlMobile);
                return matched;
            }
            if (candidates.contains(matched.getMobile())) {
                return matched;
            }
        }
        return null;
    }

    private SysUserEntity createVoiceBindUserInNewTx(String preferredUsername, String intlMobile) {
        if (transactionManager == null) {
            return doCreateVoiceBindUser(preferredUsername, intlMobile);
        }
        TransactionTemplate template = new TransactionTemplate(transactionManager);
        template.setPropagationBehavior(TransactionDefinition.PROPAGATION_REQUIRES_NEW);
        return template.execute(status -> doCreateVoiceBindUser(preferredUsername, intlMobile));
    }

    private SysUserEntity doCreateVoiceBindUser(String preferredUsername, String intlMobile) {
        String username = resolveAvailableUsername(preferredUsername);
        SysUserEntity entity = new SysUserEntity();
        entity.setUsername(username);
        entity.setMobile(intlMobile);
        entity.setPassword(PasswordUtils.encode(generatePassword()));
        entity.setSuperAdmin(SuperAdminEnum.NO.value());
        entity.setRoleType(UserRoleTypeEnum.USER.value());
        entity.setAccountType(UserAccountTypeEnum.VOICE_BIND.value());
        entity.setAllowLogin(0);
        entity.setStatus(1);
        entity.setSmsOtaEnabled(0);
        insert(entity);
        return entity;
    }

    private String resolveAvailableUsername(String preferred) {
        if (getByUsername(preferred) == null) {
            return preferred;
        }
        String prefixed = "voice_" + preferred;
        if (prefixed.length() <= 50 && getByUsername(prefixed) == null) {
            return prefixed;
        }
        for (int i = 0; i < 8; i++) {
            String candidate = "voice_" + preferred + "_" + (1000 + random.nextInt(9000));
            if (candidate.length() <= 50 && getByUsername(candidate) == null) {
                return candidate;
            }
        }
        return ("v_" + System.currentTimeMillis()).substring(0, Math.min(50, ("v_" + System.currentTimeMillis()).length()));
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
        entity.setAccountType(UserAccountTypeEnum.NORMAL.value());
        entity.setAllowLogin(1);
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
                .like(StringUtils.isNotBlank(dto.getMobile()), "mobile", dto.getMobile())
                .eq(dto.getAccountType() != null, "account_type", dto.getAccountType())
                .eq(dto.getAllowLogin() != null, "allow_login", dto.getAllowLogin());
        if (dto.getUserIds() != null && !dto.getUserIds().isEmpty()) {
            queryWrapper.in("id", dto.getUserIds());
        }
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
            adminPageUserVO.setAccountType(resolveAccountType(user));
            adminPageUserVO.setAllowLogin(resolveAllowLogin(user));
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
        if (status == null || (status != 0 && status != 1)) {
            throw new RenException(ErrorCode.PARAMS_GET_ERROR);
        }
        if (userIds == null || userIds.length == 0) {
            return;
        }
        if (status == 0) {
            int disablingSuperAdmins = 0;
            for (String userId : userIds) {
                SysUserEntity user = baseDao.selectById(Long.parseLong(userId));
                if (user != null && isSuperAdmin(user)) {
                    disablingSuperAdmins++;
                }
            }
            if (disablingSuperAdmins > 0 && countSuperAdmins() - disablingSuperAdmins < 1) {
                throw new RenException(ErrorCode.CANNOT_DISABLE_SUPER_ADMIN);
            }
        }
        Date expireNow = DateUtil.offsetMinute(new Date(), -1);
        for (String userId : userIds) {
            long uid = Long.parseLong(userId);
            SysUserEntity entity = new SysUserEntity();
            entity.setId(uid);
            entity.setStatus(status);
            updateById(entity);
            if (status == 0 && sysUserTokenDao != null) {
                sysUserTokenDao.logout(uid, expireNow);
            }
        }
    }

    @Override
    @Transactional(rollbackFor = Exception.class)
    public void changeAllowLogin(Integer allowLogin, String[] userIds) {
        if (allowLogin == null || (allowLogin != 0 && allowLogin != 1)) {
            throw new RenException(ErrorCode.PARAMS_GET_ERROR);
        }
        if (userIds == null || userIds.length == 0) {
            return;
        }
        if (allowLogin == 0) {
            int disablingSuperAdmins = 0;
            for (String userId : userIds) {
                SysUserEntity user = baseDao.selectById(Long.parseLong(userId));
                if (user != null && isSuperAdmin(user)) {
                    disablingSuperAdmins++;
                }
            }
            if (disablingSuperAdmins > 0 && countSuperAdmins() - disablingSuperAdmins < 1) {
                throw new RenException(ErrorCode.CANNOT_DISABLE_SUPER_ADMIN);
            }
        }
        Date expireNow = DateUtil.offsetMinute(new Date(), -1);
        for (String userId : userIds) {
            long uid = Long.parseLong(userId);
            SysUserEntity entity = new SysUserEntity();
            entity.setId(uid);
            entity.setAllowLogin(allowLogin);
            updateById(entity);
            if (allowLogin == 0 && sysUserTokenDao != null) {
                sysUserTokenDao.logout(uid, expireNow);
            }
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
        entity.setAccountType(UserAccountTypeEnum.NORMAL.value());
        entity.setAllowLogin(1);
        entity.setSuperAdmin(SuperAdminEnum.NO.value());
        insert(entity);
    }

    @Override
    public String assertMobileAvailable(Long excludeUserId, String mobile) {
        String normalized = StringUtils.trimToEmpty(mobile);
        if (!ValidatorUtils.isValidPhone(normalized)) {
            throw new RenException(ErrorCode.PHONE_FORMAT_ERROR);
        }
        List<String> candidates = mobileCandidates(normalized);
        QueryWrapper<SysUserEntity> wrapper = new QueryWrapper<SysUserEntity>()
                .in("mobile", candidates);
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

    public static String normalizeToIntlMobile(String rawPhone) {
        String trimmed = StringUtils.trimToEmpty(rawPhone).replaceAll("[\\s\\-]", "");
        if (StringUtils.isBlank(trimmed)) {
            return null;
        }
        if (CN_MOBILE_11.matcher(trimmed).matches()) {
            return CN_COUNTRY_CODE + trimmed;
        }
        if (ValidatorUtils.isValidPhone(trimmed)) {
            return trimmed;
        }
        return null;
    }

    public static String extractLocalChinaMobile(String mobile) {
        String trimmed = StringUtils.trimToEmpty(mobile).replaceAll("[\\s\\-]", "");
        if (CN_MOBILE_11.matcher(trimmed).matches()) {
            return trimmed;
        }
        if (trimmed.startsWith(CN_COUNTRY_CODE)) {
            String rest = trimmed.substring(CN_COUNTRY_CODE.length());
            if (CN_MOBILE_11.matcher(rest).matches()) {
                return rest;
            }
        }
        return null;
    }

    public static List<String> mobileCandidates(String rawPhone) {
        String intl = normalizeToIntlMobile(rawPhone);
        if (intl == null) {
            return List.of();
        }
        Set<String> set = new LinkedHashSet<>();
        set.add(intl);
        String local11 = extractLocalChinaMobile(intl);
        if (local11 != null) {
            set.add(local11);
        }
        return new ArrayList<>(set);
    }

    public static boolean isLoginAllowed(Integer allowLogin) {
        return !Integer.valueOf(0).equals(allowLogin);
    }

    private Integer resolveAccountType(SysUserEntity user) {
        if (user.getAccountType() != null && UserAccountTypeEnum.isValid(user.getAccountType())) {
            return user.getAccountType();
        }
        return UserAccountTypeEnum.NORMAL.value();
    }

    private Integer resolveAllowLogin(SysUserEntity user) {
        if (user.getAllowLogin() != null) {
            return user.getAllowLogin();
        }
        return 1;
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
