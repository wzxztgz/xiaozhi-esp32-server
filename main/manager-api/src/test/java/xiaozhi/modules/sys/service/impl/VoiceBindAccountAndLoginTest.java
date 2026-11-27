package xiaozhi.modules.sys.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.Date;
import java.util.List;

import org.apache.shiro.authc.DisabledAccountException;
import org.apache.shiro.authc.LockedAccountException;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.MockedStatic;
import org.springframework.test.util.ReflectionTestUtils;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;

import xiaozhi.common.constant.Constant;
import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.common.page.TokenDTO;
import xiaozhi.common.utils.MessageUtils;
import xiaozhi.common.utils.Result;
import xiaozhi.common.utils.Sm2DecryptUtil;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.device.service.DeviceService;
import xiaozhi.modules.security.controller.LoginController;
import xiaozhi.modules.security.dao.SysUserTokenDao;
import xiaozhi.modules.security.dto.LoginDTO;
import xiaozhi.modules.sys.dto.RetrievePasswordDTO;
import xiaozhi.modules.security.entity.SysUserTokenEntity;
import xiaozhi.modules.security.oauth2.Oauth2Realm;
import xiaozhi.modules.security.oauth2.Oauth2Token;
import xiaozhi.modules.security.password.PasswordUtils;
import xiaozhi.modules.security.service.CaptchaService;
import xiaozhi.modules.security.service.ShiroService;
import xiaozhi.modules.security.service.SysUserTokenService;
import xiaozhi.modules.security.service.impl.SysUserTokenServiceImpl;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.dto.SysUserDTO;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.enums.UserRoleTypeEnum;
import xiaozhi.modules.sys.enums.SuperAdminEnum;
import xiaozhi.modules.sys.enums.UserAccountTypeEnum;
import xiaozhi.modules.sys.service.SysDictDataService;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.service.SysUserService;

@DisplayName("语音绑定动态建号与登录开关拦截测试")
class VoiceBindAccountAndLoginTest {

    private MockedStatic<MessageUtils> messageUtilsMock;

    @BeforeEach
    void setUp() {
        messageUtilsMock = mockStatic(MessageUtils.class);
        messageUtilsMock.when(() -> MessageUtils.getMessage(anyInt()))
                .thenAnswer(inv -> "err-" + inv.getArgument(0));
    }

    @AfterEach
    void tearDown() {
        if (messageUtilsMock != null) {
            messageUtilsMock.close();
        }
    }

    @Test
    @DisplayName("首次语音绑定手机号动态创建 voice_bind 账号，默认 status=1 且 allow_login=0")
    void findOrCreateVoiceBindUserCreatesNewDisabledLoginAccount() {
        SysUserDao dao = mock(SysUserDao.class);
        SysUserTokenDao tokenDao = mock(SysUserTokenDao.class);
        when(dao.selectList(any(QueryWrapper.class))).thenReturn(List.of());
        when(dao.selectCount(any(QueryWrapper.class))).thenReturn(0L);
        when(dao.insert(any(SysUserEntity.class))).thenAnswer(inv -> {
            SysUserEntity entity = inv.getArgument(0);
            entity.setId(2001L);
            return 1;
        });

        SysUserServiceImpl service = createService(dao, tokenDao);
        SysUserEntity created = service.findOrCreateVoiceBindUser("13800138000", true);

        assertNotNull(created);
        assertEquals(2001L, created.getId());
        assertEquals("13800138000", created.getUsername());
        assertEquals("+8613800138000", created.getMobile());
        assertEquals(UserAccountTypeEnum.VOICE_BIND.value(), created.getAccountType());
        assertEquals(0, created.getAllowLogin());
        assertEquals(1, created.getStatus());
        assertEquals(SuperAdminEnum.NO.value(), created.getSuperAdmin());
        assertEquals(UserRoleTypeEnum.USER.value(), created.getRoleType());
        assertEquals(0, created.getSmsOtaEnabled());
    }

    @Test
    @DisplayName("同一手机号多次绑定复用同一账号，allow_login=0 不影响继续绑定")
    void findOrCreateVoiceBindUserReusesExistingAccountWhenLoginForbidden() {
        SysUserDao dao = mock(SysUserDao.class);
        SysUserTokenDao tokenDao = mock(SysUserTokenDao.class);
        SysUserEntity existing = voiceUser(2001L, "13800138000", "+8613800138000", 1, 0);
        when(dao.selectList(any(QueryWrapper.class))).thenReturn(List.of(existing));

        SysUserServiceImpl service = createService(dao, tokenDao);
        SysUserEntity reused = service.findOrCreateVoiceBindUser("+8613800138000", true);

        assertEquals(2001L, reused.getId());
        assertEquals(UserAccountTypeEnum.VOICE_BIND.value(), reused.getAccountType());
        assertEquals(0, reused.getAllowLogin());
        assertEquals(1, reused.getStatus());
        verify(dao, never()).insert(any(SysUserEntity.class));
    }

    @Test
    @DisplayName("已有普通账号匹配手机号时直接复用，不改动原有 account_type/allow_login/status")
    void findOrCreateVoiceBindUserPreservesExistingNormalAccountFlags() {
        SysUserDao dao = mock(SysUserDao.class);
        SysUserTokenDao tokenDao = mock(SysUserTokenDao.class);
        SysUserEntity normal = new SysUserEntity();
        normal.setId(3001L);
        normal.setUsername("alice");
        normal.setMobile("+8613900139000");
        normal.setAccountType(UserAccountTypeEnum.NORMAL.value());
        normal.setAllowLogin(1);
        normal.setStatus(1);
        when(dao.selectList(any(QueryWrapper.class))).thenReturn(List.of(normal));

        SysUserServiceImpl service = createService(dao, tokenDao);
        SysUserEntity reused = service.findOrCreateVoiceBindUser("13900139000", true);

        assertEquals(3001L, reused.getId());
        assertEquals(UserAccountTypeEnum.NORMAL.value(), reused.getAccountType());
        assertEquals(1, reused.getAllowLogin());
        assertEquals(1, reused.getStatus());
        verify(dao, never()).insert(any(SysUserEntity.class));
    }

    @Test
    @DisplayName("总开关 status=0 的账号实时语音绑定被拒绝，但历史迁移模式可复用归属")
    void findOrCreateVoiceBindUserRespectsMasterStatusSwitch() {
        SysUserDao dao = mock(SysUserDao.class);
        SysUserTokenDao tokenDao = mock(SysUserTokenDao.class);
        SysUserEntity disabled = voiceUser(2002L, "13800138001", "+8613800138001", 0, 0);
        when(dao.selectList(any(QueryWrapper.class))).thenReturn(List.of(disabled));

        SysUserServiceImpl service = createService(dao, tokenDao);

        RenException ex = assertThrows(RenException.class,
                () -> service.findOrCreateVoiceBindUser("13800138001", true));
        assertEquals(ErrorCode.ACCOUNT_LOCK, ex.getCode());

        SysUserEntity migrated = service.findOrCreateVoiceBindUser("13800138001", false);
        assertEquals(2002L, migrated.getId());
    }

    @Test
    @DisplayName("禁止登录立即踢出旧 Token 且不修改 status；唯一超管禁止关闭登录权限")
    void changeAllowLoginRevokesTokensAndProtectsLastSuperAdmin() {
        SysUserDao dao = mock(SysUserDao.class);
        SysUserTokenDao tokenDao = mock(SysUserTokenDao.class);

        SysUserEntity normalUser = voiceUser(2001L, "13800138000", "+8613800138000", 1, 1);
        when(dao.selectById(2001L)).thenReturn(normalUser);

        SysUserServiceImpl service = createService(dao, tokenDao);
        service.changeAllowLogin(0, new String[] { "2001" });

        ArgumentCaptor<SysUserEntity> captor = ArgumentCaptor.forClass(SysUserEntity.class);
        verify(dao).updateById(captor.capture());
        assertEquals(2001L, captor.getValue().getId());
        assertEquals(0, captor.getValue().getAllowLogin());
        verify(tokenDao).logout(eq(2001L), any(Date.class));

        // 唯一超管不可禁止登录
        SysUserEntity soleAdmin = new SysUserEntity();
        soleAdmin.setId(1L);
        soleAdmin.setSuperAdmin(SuperAdminEnum.YES.value());
        soleAdmin.setRoleType(UserRoleTypeEnum.SUPER_ADMIN.value());
        soleAdmin.setStatus(1);
        soleAdmin.setAllowLogin(1);
        when(dao.selectById(1L)).thenReturn(soleAdmin);
        when(dao.selectCount(any(QueryWrapper.class))).thenReturn(0L);

        RenException ex = assertThrows(RenException.class,
                () -> service.changeAllowLogin(0, new String[] { "1" }));
        assertEquals(ErrorCode.CANNOT_DISABLE_SUPER_ADMIN, ex.getCode());
    }

    @Test
    @DisplayName("LoginController.login 与 retrievePassword 严格拦截 status=0 与 allow_login=0，开启后允许手机号登录")
    void loginControllerEnforcesAllowLoginAndStatus() {
        SysUserService userService = mock(SysUserService.class);
        SysUserTokenService tokenService = mock(SysUserTokenService.class);
        CaptchaService captchaService = mock(CaptchaService.class);
        SysParamsService paramsService = mock(SysParamsService.class);
        SysDictDataService dictDataService = mock(SysDictDataService.class);

        LoginController controller = new LoginController(
                userService, tokenService, captchaService, paramsService, dictDataService);
        String encoded = PasswordUtils.encode("Secret123!");

        try (MockedStatic<Sm2DecryptUtil> sm2Mock = mockStatic(Sm2DecryptUtil.class)) {
            sm2Mock.when(() -> Sm2DecryptUtil.decryptAndValidateCaptcha(anyString(), anyString(), any(), any()))
                    .thenAnswer(inv -> inv.getArgument(0));

            // 1. allow_login=0 禁止登录
            SysUserDTO forbidden = dto(2001L, "13800138000", "+8613800138000", encoded, 1, 0);
            when(userService.getByLoginIdentifier("+8613800138000")).thenReturn(forbidden);

            LoginDTO loginDto = new LoginDTO();
            loginDto.setUsername("+8613800138000");
            loginDto.setPassword("Secret123!");
            loginDto.setCaptchaId("cid");
            loginDto.setMobileCaptcha("1234");

            RenException forbidEx = assertThrows(RenException.class, () -> controller.login(loginDto));
            assertEquals(ErrorCode.ACCOUNT_LOGIN_FORBIDDEN, forbidEx.getCode());

            // 2. status=0 账号已停用
            SysUserDTO locked = dto(2002L, "13800138001", "+8613800138001", encoded, 0, 1);
            when(userService.getByLoginIdentifier("13800138001")).thenReturn(locked);
            loginDto.setUsername("13800138001");
            RenException lockEx = assertThrows(RenException.class, () -> controller.login(loginDto));
            assertEquals(ErrorCode.ACCOUNT_LOCK, lockEx.getCode());

            // 3. 超管开启 allow_login=1 后可用手机号正常登录
            SysUserDTO allowed = dto(2001L, "13800138000", "+8613800138000", encoded, 1, 1);
            when(userService.getByLoginIdentifier("13800138000")).thenReturn(allowed);
            TokenDTO tokenDTO = new TokenDTO();
            tokenDTO.setToken("tok-ok");
            when(tokenService.createToken(2001L)).thenReturn(new Result<TokenDTO>().ok(tokenDTO));
            loginDto.setUsername("13800138000");
            Result<TokenDTO> loginRes = controller.login(loginDto);
            assertEquals("tok-ok", loginRes.getData().getToken());

            // 4. retrievePassword 在 allow_login=0 时被拒绝
            when(paramsService.getValueObject(
                    Constant.SysMSMParam.SERVER_ENABLE_MOBILE_REGISTER.getValue(), Boolean.class))
                    .thenReturn(true);
            when(userService.getByLoginIdentifier("+8613800138000")).thenReturn(forbidden);

            RetrievePasswordDTO retrieveDTO = new RetrievePasswordDTO();
            retrieveDTO.setPhone("+8613800138000");
            retrieveDTO.setCode("654321");
            retrieveDTO.setPassword("NewPass123!");
            retrieveDTO.setCaptchaId("cid");
            RenException retrieveEx = assertThrows(RenException.class, () -> controller.retrievePassword(retrieveDTO));
            assertEquals(ErrorCode.ACCOUNT_LOGIN_FORBIDDEN, retrieveEx.getCode());
        }
    }

    @Test
    @DisplayName("SysUserTokenServiceImpl.refreshToken 与 Oauth2Realm 拦截 allow_login=0 与 status=0")
    void refreshTokenAndOauth2RealmEnforceAllowLoginAndStatus() {
        SysUserTokenDao tokenDao = mock(SysUserTokenDao.class);
        SysUserService userService = mock(SysUserService.class);
        SysUserTokenServiceImpl tokenService = new SysUserTokenServiceImpl(userService);
        ReflectionTestUtils.setField(tokenService, "baseDao", tokenDao);

        SysUserTokenEntity tokenEntity = new SysUserTokenEntity();
        tokenEntity.setUserId(2001L);
        tokenEntity.setToken("old-token");
        tokenEntity.setExpireDate(new Date(System.currentTimeMillis() + 60_000));
        when(tokenDao.getByToken("old-token")).thenReturn(tokenEntity);
        when(userService.getByUserId(2001L))
                .thenReturn(dto(2001L, "13800138000", "+8613800138000", "hash", 1, 0));

        RenException refreshEx = assertThrows(RenException.class, () -> tokenService.refreshToken("old-token"));
        assertEquals(ErrorCode.ACCOUNT_LOGIN_FORBIDDEN, refreshEx.getCode());

        // Oauth2Realm 拦截
        ShiroService shiroService = mock(ShiroService.class);
        Oauth2Realm realm = new Oauth2Realm();
        ReflectionTestUtils.setField(realm, "shiroService", shiroService);

        when(shiroService.getByToken("old-token")).thenReturn(tokenEntity);
        when(shiroService.getUser(2001L))
                .thenReturn(voiceUser(2001L, "13800138000", "+8613800138000", 1, 0));
        assertThrows(DisabledAccountException.class,
                () -> ReflectionTestUtils.invokeMethod(realm, "doGetAuthenticationInfo", new Oauth2Token("old-token")));

        when(shiroService.getUser(2001L))
                .thenReturn(voiceUser(2001L, "13800138000", "+8613800138000", 0, 1));
        assertThrows(LockedAccountException.class,
                () -> ReflectionTestUtils.invokeMethod(realm, "doGetAuthenticationInfo", new Oauth2Token("old-token")));
    }

    private SysUserServiceImpl createService(SysUserDao dao, SysUserTokenDao tokenDao) {
        SysUserServiceImpl service = new SysUserServiceImpl(
                dao,
                mock(DeviceService.class),
                mock(AgentService.class),
                mock(SysParamsService.class),
                mock(CaptchaService.class),
                tokenDao,
                null);
        ReflectionTestUtils.setField(service, "baseDao", dao);
        return service;
    }

    private SysUserEntity voiceUser(Long id, String username, String mobile, int status, int allowLogin) {
        SysUserEntity entity = new SysUserEntity();
        entity.setId(id);
        entity.setUsername(username);
        entity.setMobile(mobile);
        entity.setAccountType(UserAccountTypeEnum.VOICE_BIND.value());
        entity.setStatus(status);
        entity.setAllowLogin(allowLogin);
        entity.setSuperAdmin(SuperAdminEnum.NO.value());
        entity.setRoleType(UserRoleTypeEnum.USER.value());
        return entity;
    }

    private SysUserDTO dto(Long id, String username, String mobile, String password, int status, int allowLogin) {
        SysUserDTO dto = new SysUserDTO();
        dto.setId(id);
        dto.setUsername(username);
        dto.setMobile(mobile);
        dto.setPassword(password);
        dto.setStatus(status);
        dto.setAllowLogin(allowLogin);
        return dto;
    }
}
