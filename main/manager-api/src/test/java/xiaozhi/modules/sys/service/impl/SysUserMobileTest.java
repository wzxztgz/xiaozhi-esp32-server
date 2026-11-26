package xiaozhi.modules.sys.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyInt;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.mockStatic;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.util.List;

import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.DisplayName;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import org.mockito.MockedStatic;

import com.baomidou.mybatisplus.core.conditions.query.QueryWrapper;
import com.baomidou.mybatisplus.extension.plugins.pagination.Page;

import xiaozhi.common.exception.ErrorCode;
import xiaozhi.common.exception.RenException;
import xiaozhi.common.page.PageData;
import xiaozhi.common.user.UserDetail;
import xiaozhi.common.utils.MessageUtils;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.device.service.DeviceService;
import xiaozhi.modules.security.service.CaptchaService;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.dto.AdminPageUserDTO;
import xiaozhi.modules.sys.dto.SysUserDTO;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.vo.AdminPageUserVO;

@DisplayName("账号手机号绑定与升级短信开关测试")
class SysUserMobileTest {

    private static final long USER_ID = 1001L;
    private static final String VALID_MOBILE = "+8613800138000";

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
    @DisplayName("验证码通过后写入手机号，且不会自动打开升级短信开关")
    void bindMobileSucceedsAfterSmsVerificationWithoutEnablingSms() {
        SysUserDao dao = mock(SysUserDao.class);
        CaptchaService captchaService = mock(CaptchaService.class);
        SysUserEntity existing = user(USER_ID, "alice", null, 0);
        when(dao.selectById(USER_ID)).thenReturn(existing);
        when(dao.selectCount(any(QueryWrapper.class))).thenReturn(0L);
        when(captchaService.validateSMSValidateCode(VALID_MOBILE, "123456", true)).thenReturn(true);

        SysUserServiceImpl service = createService(dao, captchaService);
        service.bindMobile(USER_ID, VALID_MOBILE, "123456");

        ArgumentCaptor<SysUserEntity> captor = ArgumentCaptor.forClass(SysUserEntity.class);
        verify(dao).updateById(captor.capture());
        assertEquals(USER_ID, captor.getValue().getId());
        assertEquals(VALID_MOBILE, captor.getValue().getMobile());
        assertNull(captor.getValue().getSmsOtaEnabled());
    }

    @Test
    @DisplayName("验证码错误时拒绝绑定")
    void bindMobileRejectsInvalidSmsCode() {
        SysUserDao dao = mock(SysUserDao.class);
        CaptchaService captchaService = mock(CaptchaService.class);
        when(dao.selectById(USER_ID)).thenReturn(user(USER_ID, "alice", null, 0));
        when(dao.selectCount(any(QueryWrapper.class))).thenReturn(0L);
        when(captchaService.validateSMSValidateCode(VALID_MOBILE, "000000", true)).thenReturn(false);

        SysUserServiceImpl service = createService(dao, captchaService);

        RenException ex = assertThrows(RenException.class,
                () -> service.bindMobile(USER_ID, VALID_MOBILE, "000000"));
        assertEquals(ErrorCode.SMS_CODE_ERROR, ex.getCode());
        verify(dao, never()).updateById(any(SysUserEntity.class));
    }

    @Test
    @DisplayName("重复手机号绑定被拒绝")
    void bindMobileRejectsDuplicateMobile() {
        SysUserDao dao = mock(SysUserDao.class);
        CaptchaService captchaService = mock(CaptchaService.class);
        when(dao.selectById(USER_ID)).thenReturn(user(USER_ID, "alice", null, 0));
        when(dao.selectCount(any(QueryWrapper.class))).thenReturn(1L);

        SysUserServiceImpl service = createService(dao, captchaService);

        RenException ex = assertThrows(RenException.class,
                () -> service.bindMobile(USER_ID, VALID_MOBILE, "123456"));
        assertEquals(ErrorCode.MOBILE_ALREADY_BOUND, ex.getCode());
        verify(dao, never()).updateById(any(SysUserEntity.class));
    }

    @Test
    @DisplayName("用户名不是手机号时不能一键绑定")
    void bindRegistrationMobileRejectsNonPhoneUsername() {
        SysUserDao dao = mock(SysUserDao.class);
        CaptchaService captchaService = mock(CaptchaService.class);
        when(dao.selectById(USER_ID)).thenReturn(user(USER_ID, "alice_admin", null, 0));

        SysUserServiceImpl service = createService(dao, captchaService);

        RenException ex = assertThrows(RenException.class,
                () -> service.bindRegistrationMobile(USER_ID, "123456"));
        assertEquals(ErrorCode.USERNAME_NOT_MOBILE, ex.getCode());
        verify(captchaService, never()).validateSMSValidateCode(any(), any(), any());
    }

    @Test
    @DisplayName("用户名是合法手机号时需验证码通过才能一键绑定")
    void bindRegistrationMobileVerifiesCodeAndSaves() {
        SysUserDao dao = mock(SysUserDao.class);
        CaptchaService captchaService = mock(CaptchaService.class);
        when(dao.selectById(USER_ID)).thenReturn(user(USER_ID, VALID_MOBILE, null, 0));
        when(dao.selectCount(any(QueryWrapper.class))).thenReturn(0L);
        when(captchaService.validateSMSValidateCode(VALID_MOBILE, "654321", true)).thenReturn(true);

        SysUserServiceImpl service = createService(dao, captchaService);
        service.bindRegistrationMobile(USER_ID, "654321");

        ArgumentCaptor<SysUserEntity> captor = ArgumentCaptor.forClass(SysUserEntity.class);
        verify(dao).updateById(captor.capture());
        assertEquals(VALID_MOBILE, captor.getValue().getMobile());
    }

    @Test
    @DisplayName("新注册用户 sms_ota_enabled 默认为 0")
    void newUserHasSmsOtaDisabledByDefault() {
        SysUserDao dao = mock(SysUserDao.class);
        when(dao.selectCount(any())).thenReturn(1L);
        when(dao.insert(any(SysUserEntity.class))).thenReturn(1);

        SysUserServiceImpl service = createService(dao, mock(CaptchaService.class));
        SysUserDTO dto = new SysUserDTO();
        dto.setUsername("newuser");
        dto.setPassword("Abc12345!");

        service.save(dto);

        ArgumentCaptor<SysUserEntity> captor = ArgumentCaptor.forClass(SysUserEntity.class);
        verify(dao).insert(captor.capture());
        assertEquals(0, captor.getValue().getSmsOtaEnabled());
    }

    @Test
    @DisplayName("未绑定手机号时不能把升级短信开关打成 1")
    void cannotEnableSmsOtaWithoutBoundMobile() {
        SysUserDao dao = mock(SysUserDao.class);
        when(dao.selectById(USER_ID)).thenReturn(user(USER_ID, "alice", null, 0));

        SysUserServiceImpl service = createService(dao, mock(CaptchaService.class));

        RenException ex = assertThrows(RenException.class, () -> service.updateSmsOtaEnabled(USER_ID, 1));
        assertEquals(ErrorCode.SMS_OTA_REQUIRES_MOBILE, ex.getCode());
        verify(dao, never()).updateById(any(SysUserEntity.class));
    }

    @Test
    @DisplayName("绑定手机号后可以打开和关闭升级短信开关")
    void canToggleSmsOtaWhenMobileBound() {
        SysUserDao dao = mock(SysUserDao.class);
        when(dao.selectById(USER_ID)).thenReturn(user(USER_ID, "alice", VALID_MOBILE, 0));

        SysUserServiceImpl service = createService(dao, mock(CaptchaService.class));
        service.updateSmsOtaEnabled(USER_ID, 1);

        ArgumentCaptor<SysUserEntity> captor = ArgumentCaptor.forClass(SysUserEntity.class);
        verify(dao).updateById(captor.capture());
        assertEquals(1, captor.getValue().getSmsOtaEnabled());
    }

    @Test
    @DisplayName("用户详情脱敏展示手机号及绑定状态")
    void userDetailMasksMobileAndComputesFlags() {
        SysUserDao dao = mock(SysUserDao.class);
        when(dao.selectById(USER_ID)).thenReturn(user(USER_ID, VALID_MOBILE, VALID_MOBILE, 0));

        SysUserServiceImpl service = createService(dao, mock(CaptchaService.class));
        UserDetail detail = service.getCurrentUserDetail(USER_ID, "tok");

        assertTrue(detail.getMobileBound());
        assertEquals("+86138****8000", detail.getMaskedMobile());
        assertEquals(0, detail.getSmsOtaEnabled());
        assertEquals(VALID_MOBILE, detail.getRegistrationMobile());

        UserDetail unbound = new UserDetail();
        SysUserServiceImpl.populateUserMobileState(user(2L, "bob", null, 1), unbound);
        assertFalse(unbound.getMobileBound());
        assertNull(unbound.getMaskedMobile());
        assertEquals(0, unbound.getSmsOtaEnabled());
        assertNull(unbound.getRegistrationMobile());
    }

    @Test
    @DisplayName("管理端用户分页返回真实 mobile 而非 username")
    void adminPageReturnsRealMobileSeparateFromUsername() {
        SysUserDao dao = mock(SysUserDao.class);
        DeviceService deviceService = mock(DeviceService.class);
        when(deviceService.selectCountByUserId(eq(USER_ID))).thenReturn(2L);

        Page<SysUserEntity> mockPage = new Page<>(1, 10, 1);
        mockPage.setRecords(List.of(user(USER_ID, "alice", VALID_MOBILE, 0)));
        when(dao.selectPage(any(), any())).thenReturn(mockPage);

        SysUserServiceImpl service = new SysUserServiceImpl(
                dao, deviceService, mock(AgentService.class),
                mock(SysParamsService.class), mock(CaptchaService.class)) {
            {
                this.baseDao = dao;
            }
        };

        AdminPageUserDTO dto = new AdminPageUserDTO();
        dto.setPage("1");
        dto.setLimit("10");
        PageData<AdminPageUserVO> pageData = service.page(dto);

        assertEquals(1, pageData.getList().size());
        AdminPageUserVO vo = pageData.getList().get(0);
        assertEquals("alice", vo.getUsername());
        assertEquals(VALID_MOBILE, vo.getMobile());
        assertEquals(0, vo.getSmsOtaEnabled());
    }

    private SysUserServiceImpl createService(SysUserDao dao, CaptchaService captchaService) {
        return new SysUserServiceImpl(
                dao, mock(DeviceService.class), mock(AgentService.class),
                mock(SysParamsService.class), captchaService) {
            {
                this.baseDao = dao;
            }
        };
    }

    private SysUserEntity user(Long id, String username, String mobile, Integer smsOtaEnabled) {
        SysUserEntity entity = new SysUserEntity();
        entity.setId(id);
        entity.setUsername(username);
        entity.setMobile(mobile);
        entity.setSmsOtaEnabled(smsOtaEnabled);
        entity.setStatus(1);
        return entity;
    }
}
