package xiaozhi.modules.voicemsg.service.impl;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNotNull;
import static org.junit.jupiter.api.Assertions.assertNull;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyCollection;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.never;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.when;

import java.net.URI;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;

import org.apache.ibatis.builder.MapperBuilderAssistant;
import org.junit.jupiter.api.Test;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpMethod;
import org.springframework.web.client.ResourceAccessException;
import org.springframework.web.client.RestTemplate;

import com.baomidou.mybatisplus.core.MybatisConfiguration;
import com.baomidou.mybatisplus.core.metadata.TableInfoHelper;
import com.fasterxml.jackson.databind.ObjectMapper;

import xiaozhi.common.exception.RenException;
import xiaozhi.common.redis.RedisUtils;
import xiaozhi.modules.agent.dao.AgentDao;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.service.AgentMcpAccessPointService;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.agent.service.AgentTemplateService;
import xiaozhi.modules.device.dao.DeviceDao;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.device.service.CellLocationService;
import xiaozhi.modules.device.service.DeviceAddressBookService;
import xiaozhi.modules.device.service.DeviceService;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.device.service.OtaReleaseService;
import xiaozhi.modules.device.service.VoiceActivationService;
import xiaozhi.modules.device.service.impl.DeviceServiceImpl;
import xiaozhi.modules.sms.service.SmsGatewaySender;
import xiaozhi.modules.sms.service.VoiceSmsCodeService;
import xiaozhi.modules.sys.service.SysParamsService;
import xiaozhi.modules.sys.service.SysUserService;
import xiaozhi.modules.sys.service.SysUserUtilService;
import xiaozhi.modules.timbre.service.TimbreService;
import xiaozhi.modules.voicecall.client.VoiceCallClient;
import xiaozhi.modules.voicecall.client.VoiceCallClient.CallResponse;
import xiaozhi.modules.voicecall.dto.VoiceCallPrepareDTO;
import xiaozhi.modules.voicemsg.client.VoiceMsgClient;
import xiaozhi.modules.voicemsg.client.VoiceMsgClient.HttpExecutor;
import xiaozhi.modules.voicemsg.client.VoiceMsgClient.RawHttpResponse;
import xiaozhi.modules.voicemsg.dto.VoiceMsgAddFriendsDTO;
import xiaozhi.modules.voicemsg.dto.VoiceMsgPrepareSendDTO;
import xiaozhi.modules.voicemsg.matcher.NicknamePhoneticMatcher;
import xiaozhi.modules.voicemsg.service.VoiceMsgService;
import xiaozhi.modules.voicemsg.vo.VoiceMsgAddFriendsVO;
import xiaozhi.modules.voicemsg.vo.VoiceMsgPrepareSendVO;

class VoiceMsgServiceImplTest {

    private final ObjectMapper objectMapper = new ObjectMapper();

    private SysParamsService configuredParams() {
        SysParamsService params = mock(SysParamsService.class);
        when(params.getValue(eq(VoiceMsgClient.PARAM_ENABLED), eq(true))).thenReturn("true");
        when(params.getValue(eq(VoiceMsgClient.PARAM_BASE_URL), eq(true))).thenReturn("https://voice.example.com/");
        when(params.getValue(eq(VoiceMsgClient.PARAM_TOKEN), eq(true))).thenReturn("secret-backend-token");
        when(params.getValue(eq(VoiceMsgClient.PARAM_TIMEOUT_MS), eq(true))).thenReturn("4000");
        return params;
    }

    private static DeviceEntity device(String id, Long userId, String mac, String agentId) {
        DeviceEntity d = new DeviceEntity();
        d.setId(id);
        d.setUserId(userId);
        d.setMacAddress(mac);
        d.setAgentId(agentId);
        return d;
    }

    private static AgentEntity agent(String id, Long userId, String ownerTitle) {
        AgentEntity a = new AgentEntity();
        a.setId(id);
        a.setUserId(userId);
        a.setOwnerTitle(ownerTitle);
        return a;
    }

    @Test
    void addFriendsResolvesOwnerTitleAndFallsBackToMacTailNickname() {
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);

        DeviceEntity caller = device("d1", 10L, "02:00:00:00:00:01", "ag-1");
        DeviceEntity peerB = device("d2", 20L, "02:00:00:00:00:02", "ag-2");
        DeviceEntity peerC = device("d3", 30L, "02:00:00:00:00:AB", "ag-3");

        when(deviceService.listByMacAddresses(eq(List.of("02:00:00:00:00:01")))).thenReturn(List.of(caller));
        when(deviceService.listByMacAddresses(eq(List.of("02:00:00:00:00:02", "02:00:00:00:00:AB"))))
                .thenReturn(List.of(peerB, peerC));
        when(agentService.listByIds(anyCollection()))
                .thenReturn(List.of(agent("ag-2", 20L, "小蓝"), agent("ag-3", 30L, null)));

        List<Map<String, Object>> capturedBodies = new ArrayList<>();
        HttpExecutor executor = (method, uri, headers, body, timeout) -> {
            assertEquals("Bearer secret-backend-token", headers.getFirst(HttpHeaders.AUTHORIZATION));
            @SuppressWarnings("unchecked")
            Map<String, Object> map = (Map<String, Object>) body;
            capturedBodies.add(map);
            String nick = String.valueOf(map.get("peer_nickname_at_friendship_creation"));
            String json = """
                    {"version":"1.0.0","request_id":"%s","code":"OK","message":"你已添加%s为好友。",
                     "data":{"account_id":"10","peer_account_id":"%s","status":"ADDED"}}
                    """.formatted(map.get("request_id"), nick, map.get("peer_account_id"));
            return new RawHttpResponse(200, new HttpHeaders(), json);
        };

        VoiceMsgClient client = new VoiceMsgClient(configuredParams(), objectMapper, executor, ms -> {});
        VoiceMsgServiceImpl service = new VoiceMsgServiceImpl(
                client, new NicknamePhoneticMatcher(), deviceService, agentService, objectMapper,
                mock(SysUserDao.class), mock(VoiceCallClient.class));

        VoiceMsgAddFriendsDTO dto = new VoiceMsgAddFriendsDTO();
        dto.setCallerMac("02:00:00:00:00:01");
        dto.setMacs(List.of("02:00:00:00:00:02", "02:00:00:00:00:ab"));
        dto.setRequestId("nearfield-001");

        VoiceMsgAddFriendsVO vo = service.addFriends(dto);

        assertEquals("OK", vo.getCode());
        assertTrue(vo.isShouldBroadcast());
        assertEquals("你已添加小蓝、尾号为ab的设备为好友。", vo.getMessage());
        assertEquals(2, capturedBodies.size());
        assertEquals("小蓝", capturedBodies.get(0).get("peer_nickname_at_friendship_creation"));
        assertEquals("尾号为ab的设备", capturedBodies.get(1).get("peer_nickname_at_friendship_creation"));
    }

    @Test
    void clientRetriesTransientErrorsPreservingSameRequestIdAndSuppressesReplayedBroadcast() {
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);
        when(deviceService.listByMacAddresses(eq(List.of("02:00:00:00:00:01"))))
                .thenReturn(List.of(device("d1", 10L, "02:00:00:00:00:01", "ag-1")));
        when(deviceService.listByMacAddresses(eq(List.of("02:00:00:00:00:02"))))
                .thenReturn(List.of(device("d2", 20L, "02:00:00:00:00:02", "ag-2")));
        when(agentService.listByIds(anyCollection())).thenReturn(List.of(agent("ag-2", 20L, "小蓝")));

        AtomicInteger attempts = new AtomicInteger(0);
        List<String> requestIds = new ArrayList<>();
        HttpExecutor executor = (method, uri, headers, body, timeout) -> {
            @SuppressWarnings("unchecked")
            Map<String, Object> map = (Map<String, Object>) body;
            requestIds.add(String.valueOf(map.get("request_id")));
            int n = attempts.incrementAndGet();
            if (n == 1) {
                throw new ResourceAccessException("read timed out");
            }
            HttpHeaders respHeaders = new HttpHeaders();
            respHeaders.set("Idempotent-Replayed", "true");
            String json = """
                    {"version":"1.0.0","request_id":"%s","code":"OK","message":"你已添加小蓝为好友。",
                     "data":{"account_id":"10","peer_account_id":"20","status":"ADDED"}}
                    """.formatted(map.get("request_id"));
            return new RawHttpResponse(200, respHeaders, json);
        };

        VoiceMsgClient client = new VoiceMsgClient(configuredParams(), objectMapper, executor, ms -> {});
        VoiceMsgServiceImpl service = new VoiceMsgServiceImpl(
                client, new NicknamePhoneticMatcher(), deviceService, agentService, objectMapper,
                mock(SysUserDao.class), mock(VoiceCallClient.class));

        VoiceMsgAddFriendsDTO dto = new VoiceMsgAddFriendsDTO();
        dto.setCallerMac("02:00:00:00:00:01");
        dto.setMacs(List.of("02:00:00:00:00:02"));
        dto.setRequestId("idem-req-01");

        VoiceMsgAddFriendsVO vo = service.addFriends(dto);

        assertEquals(2, attempts.get());
        assertEquals(List.of("idem-req-01", "idem-req-01"), requestIds);
        // 幂等重放回执不重复播报
        assertFalse(vo.isShouldBroadcast());
    }

    @Test
    void prepareSendMessageSupportsMultiFriendsHomophonesAllLatestDevicesAndPartialUnmatched() {
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);

        // 发送方
        DeviceEntity senderDev = device("s1", 10L, "02:00:00:00:00:01", "ag-sender");
        when(deviceService.listByMacAddresses(eq(List.of("02:00:00:00:00:01")))).thenReturn(List.of(senderDev));
        when(agentService.listByIds(eq(List.of("ag-sender")))).thenReturn(List.of(agent("ag-sender", 10L, "小星")));

        // 好友 B(20L) 有两台最新设备；好友 C(30L) 加好友时叫“老王”，最新改名“土豆”，有一台设备
        DeviceEntity bDev1 = device("b1", 20L, "02:00:00:00:00:02", "ag-b1");
        DeviceEntity bDev2 = device("b2", 20L, "03:00:00:00:00:02", "ag-b2");
        DeviceEntity cDev1 = device("c1", 30L, "05:00:00:00:00:02", "ag-c1");

        when(deviceService.listByUserIds(anyCollection())).thenReturn(List.of(bDev1, bDev2, cDev1));
        when(agentService.listByUserIds(anyCollection())).thenReturn(List.of(
                agent("ag-b1", 20L, "小蓝"),
                agent("ag-b2", 20L, "小蓝"),
                agent("ag-c1", 30L, "土豆")));

        List<Map<String, Object>> batchRequests = new ArrayList<>();
        HttpExecutor executor = (HttpMethod method, URI uri, HttpHeaders headers, Object body, int timeout) -> {
            if (method == HttpMethod.GET && uri.getPath().equals("/v1/friendships")) {
                String json = """
                        {"version":"1.0.0","request_id":"fl-1","code":"OK","message":"已查到好友列表。",
                         "data":{"account_id":"10","friends":[
                           {"account_id":"20","nickname_at_friendship_creation":"小蓝"},
                           {"account_id":"30","nickname_at_friendship_creation":"老王"}
                         ]}}
                        """;
                return new RawHttpResponse(200, new HttpHeaders(), json);
            }
            if (method == HttpMethod.POST && uri.getPath().equals("/v1/message-batches")) {
                @SuppressWarnings("unchecked")
                Map<String, Object> reqMap = (Map<String, Object>) body;
                batchRequests.add(reqMap);
                String json = """
                        {
                          "version": "1.0.0",
                          "request_id": "send-001",
                          "code": "OK",
                          "message": "可以给小蓝留言。老王这次收不到。",
                          "data": {
                            "batch_id": "batch_multi_001",
                            "sender_account_id": "10",
                            "sender_mac": "02:00:00:00:00:01",
                            "state": "pending",
                            "created_at": "2026-12-02T10:00:00+08:00",
                            "results": [
                              {"account_id": "20", "receiver_mac": "02:00:00:00:00:02", "status": "pending", "code": "OK", "message": "可以给对方发留言。"},
                              {"account_id": "20", "receiver_mac": "03:00:00:00:00:02", "status": "pending", "code": "OK", "message": "可以给对方发留言。"},
                              {"account_id": "30", "receiver_mac": "05:00:00:00:00:02", "status": "failed", "code": "PEER_REMOVED", "message": "你现在不能给对方发留言。"}
                            ],
                            "upload": {
                              "method": "PUT",
                              "url": "https://voice.example.com/v1/audio/uploads/batch_multi_001",
                              "token": "upload-once-token",
                              "content_type": "application/octet-stream",
                              "expires_at": "2026-12-02T10:03:00+08:00",
                              "valid_for_seconds": 180,
                              "processing_timeout_seconds": 60,
                              "max_bytes": 2097152,
                              "max_recording_seconds": 30
                            }
                          }
                        }
                        """;
                return new RawHttpResponse(200, new HttpHeaders(), json);
            }
            throw new AssertionError("Unexpected request: " + method + " " + uri);
        };

        VoiceMsgClient client = new VoiceMsgClient(configuredParams(), objectMapper, executor, ms -> {});
        VoiceMsgServiceImpl service = new VoiceMsgServiceImpl(
                client, new NicknamePhoneticMatcher(), deviceService, agentService, objectMapper,
                mock(SysUserDao.class), mock(VoiceCallClient.class));

        // 同时说：同音“小兰”(匹配20L小蓝的两台设备)、最新昵称“土豆”(匹配30L)、不存在的“阿强”
        VoiceMsgPrepareSendDTO dto = new VoiceMsgPrepareSendDTO();
        dto.setSenderMac("02:00:00:00:00:01");
        dto.setNicknames(List.of("小兰", "土豆", "阿强"));

        VoiceMsgPrepareSendVO vo = service.prepareSendMessage(dto);

        assertEquals("OK", vo.getCode());
        assertTrue(vo.isShouldBroadcast());
        assertNotNull(vo.getData());
        assertEquals("batch_multi_001", vo.getData().get("batch_id"));
        assertNotNull(vo.getData().get("upload"));

        // 核对汇总提交了 20L 的两台最新设备和 30L 的一台最新设备，共 3 个 targets
        assertEquals(1, batchRequests.size());
        @SuppressWarnings("unchecked")
        List<Map<String, String>> targets = (List<Map<String, String>>) batchRequests.get(0).get("targets");
        assertEquals(3, targets.size());
        assertEquals("小星", batchRequests.get(0).get("sender_nickname"));

        // 核对多人部分成功 + 本地未命中称呼的合并播报
        assertEquals("可以给小蓝留言。土豆这次收不到。没有在你的好友里找到阿强。", vo.getMessage());
    }

    @Test
    void confirmsSameNameAndHomophonesBeforeSendingOrRemoving() throws Exception {
        TableInfoHelper.initTableInfo(new MapperBuilderAssistant(new MybatisConfiguration(), "voice-msg"),
                SysUserEntity.class);
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);
        SysUserDao users = mock(SysUserDao.class);
        VoiceMsgClient client = mock(VoiceMsgClient.class);
        when(client.isEnabledAndConfigured()).thenReturn(true);
        when(client.listFriendships(null, "10")).thenReturn(new VoiceMsgClient.VoiceMsgApiResponse(
                200, "list", "OK", "", objectMapper.readTree("""
                        {"friends":[
                          {"account_id":"20","nickname_at_friendship_creation":"小蓝"},
                          {"account_id":"30","nickname_at_friendship_creation":"小兰"},
                          {"account_id":"40","nickname_at_friendship_creation":"小蓝"},
                          {"account_id":"50","nickname_at_friendship_creation":"土豆"}
                        ]}
                        """), false, false));
        String senderMac = "02:00:00:00:00:01";
        String selectedMac = "02:00:00:00:00:03";
        String potatoMac = "02:00:00:00:00:05";
        when(deviceService.listByMacAddresses(List.of(senderMac)))
                .thenReturn(List.of(device("s", 10L, senderMac, null)));
        when(deviceService.listByUserIds(anyCollection())).thenReturn(List.of(
                device("b", 20L, "02:00:00:00:00:02", null),
                device("c", 30L, selectedMac, null),
                device("d", 50L, potatoMac, null)));
        SysUserEntity user = new SysUserEntity();
        user.setId(30L);
        user.setMobile("13800000123");
        when(users.selectList(any())).thenReturn(List.of(user));
        VoiceMsgServiceImpl service = new VoiceMsgServiceImpl(
                client, new NicknamePhoneticMatcher(), deviceService, agentService, objectMapper, users, mock(VoiceCallClient.class));

        VoiceMsgPrepareSendDTO dto = new VoiceMsgPrepareSendDTO();
        dto.setSenderMac(senderMac);
        dto.setNicknames(List.of("小蓝", "土豆"));
        VoiceMsgPrepareSendVO pending = service.prepareSendMessage(dto);
        assertEquals("CONFIRM_REQUIRED", pending.getCode());
        assertEquals(Map.of("土豆", "50"), pending.getData().get("resolved"));
        assertEquals(Map.of("小蓝", List.of(
                Map.of("accountId", "20", "nickname", "小蓝", "phoneSuffix", ""),
                Map.of("accountId", "40", "nickname", "小蓝", "phoneSuffix", ""),
                Map.of("accountId", "30", "nickname", "小兰", "phoneSuffix", "0123"))),
                pending.getData().get("choices"));
        verify(client, never()).createMessageBatch(any(), any(), any(), any(), any());

        dto.setConfirmedSenderAccountId("10");
        dto.setSelectedAccounts(Map.of("小蓝", "999", "土豆", "50"));
        assertEquals("SELECTION_CHANGED", service.prepareSendMessage(dto).getCode());
        verify(client, never()).createMessageBatch(any(), any(), any(), any(), any());

        dto.setSelectedAccounts(Map.of("小蓝", "30", "土豆", "50"));
        var targets = List.of(Map.of("account_id", "30", "receiver_mac", selectedMac),
                Map.of("account_id", "50", "receiver_mac", potatoMac));
        when(client.createMessageBatch(eq(null), eq("10"), eq(senderMac), any(), eq(targets)))
                .thenReturn(new VoiceMsgClient.VoiceMsgApiResponse(
                        200, "batch", "OK", "", objectMapper.readTree("{\"upload\":{}}"), false, false));
        assertEquals("OK", service.prepareSendMessage(dto).getCode());
        verify(client).createMessageBatch(eq(null), eq("10"), eq(senderMac), any(), eq(targets));

        dto.setNicknames(List.of("小蓝"));
        dto.setSelectedAccounts(null);
        assertEquals("CONFIRM_REQUIRED", service.removeFriend(dto).getCode());
        verify(client, never()).removeFriendship(any(), any(), any(), any());

        dto.setSelectedAccounts(Map.of("小蓝", "30"));
        when(client.removeFriendship(null, "10", "30", null))
                .thenReturn(new VoiceMsgClient.VoiceMsgApiResponse(200, "remove", "OK", "", null, false, false));
        assertEquals("OK", service.removeFriend(dto).getCode());
        verify(client).removeFriendship(null, "10", "30", null);
    }

    @Test
    void prepareSendMessageHandlesNoValidTargetsWithoutReturningUpload() {
        DeviceService deviceService = mock(DeviceService.class);
        AgentService agentService = mock(AgentService.class);

        when(deviceService.listByMacAddresses(eq(List.of("02:00:00:00:00:01"))))
                .thenReturn(List.of(device("s1", 10L, "02:00:00:00:00:01", "ag-s")));
        when(agentService.listByIds(eq(List.of("ag-s")))).thenReturn(List.of(agent("ag-s", 10L, "小星")));
        when(deviceService.listByUserIds(anyCollection()))
                .thenReturn(List.of(device("c1", 30L, "05:00:00:00:00:02", "ag-c")));
        when(agentService.listByUserIds(anyCollection()))
                .thenReturn(List.of(agent("ag-c", 30L, "土豆")));

        HttpExecutor executor = (method, uri, headers, body, timeout) -> {
            if (method == HttpMethod.GET) {
                return new RawHttpResponse(200, new HttpHeaders(), """
                        {"version":"1.0.0","request_id":"fl-2","code":"OK","message":"已查到好友列表。",
                         "data":{"account_id":"10","friends":[{"account_id":"30","nickname_at_friendship_creation":"土豆"}]}}
                        """);
            }
            return new RawHttpResponse(422, new HttpHeaders(), """
                    {"version":"1.0.0","request_id":"send-rej","code":"NO_VALID_TARGETS",
                     "message":"你的留言暂时发不出去。",
                     "data":{"results":[{"account_id":"30","receiver_mac":"05:00:00:00:00:02","status":"failed","code":"PEER_REMOVED","message":"你现在不能给对方发留言。"}]}}
                    """);
        };

        VoiceMsgClient client = new VoiceMsgClient(configuredParams(), objectMapper, executor, ms -> {});
        VoiceMsgServiceImpl service = new VoiceMsgServiceImpl(
                client, new NicknamePhoneticMatcher(), deviceService, agentService, objectMapper,
                mock(SysUserDao.class), mock(VoiceCallClient.class));

        VoiceMsgPrepareSendDTO dto = new VoiceMsgPrepareSendDTO();
        dto.setSenderMac("02:00:00:00:00:01");
        dto.setNicknames(List.of("土豆"));

        VoiceMsgPrepareSendVO vo = service.prepareSendMessage(dto);

        assertEquals("NO_VALID_TARGETS", vo.getCode());
        assertEquals("你的留言暂时发不出去。", vo.getMessage());
        assertNull(vo.getData());
    }

    @Test
    void prepareCallGroupsByAccountAndReturnsOnlyCallMetadata() throws Exception {
        DeviceService devices = mock(DeviceService.class);
        AgentService agents = mock(AgentService.class);
        VoiceMsgClient friends = mock(VoiceMsgClient.class);
        VoiceCallClient calls = mock(VoiceCallClient.class);
        String callerMac = "02:00:00:00:00:01";
        String firstMac = "02:00:00:00:00:02";
        String secondMac = "02:00:00:00:00:0A";
        String thirdMac = "02:00:00:00:00:03";
        when(devices.listByMacAddresses(List.of(callerMac)))
                .thenReturn(List.of(device("caller", 10L, callerMac, null)));
        when(devices.listByUserIds(anyCollection())).thenReturn(List.of(
                device("b2", 20L, "02:00:00:00:00:0a", null),
                device("b1", 20L, firstMac, null),
                device("c1", 30L, thirdMac, null)));
        when(friends.listFriendships(null, "10")).thenReturn(new VoiceMsgClient.VoiceMsgApiResponse(
                200, "friends-1", "OK", "", objectMapper.readTree("""
                        {"friends":[{"account_id":"20","nickname_at_friendship_creation":"小蓝"},
                                    {"account_id":"30","nickname_at_friendship_creation":"土豆"}]}
                        """), false, false));
        when(calls.isEnabled()).thenReturn(true);
        when(calls.createCall(any(), any(), any(), any(), any(), any())).thenReturn(new CallResponse(
                "OK", "正在呼叫。", objectMapper.readTree("""
                        {"call_id":"call_001","expires_at":"2026-12-14T11:00:30+08:00",
                         "state":"ringing","mqtt":"unexpected","media_key":"unexpected"}
                        """)));

        VoiceMsgServiceImpl service = new VoiceMsgServiceImpl(
                friends, new NicknamePhoneticMatcher(), devices, agents, objectMapper, mock(SysUserDao.class), calls);
        VoiceCallPrepareDTO dto = new VoiceCallPrepareDTO();
        dto.setRequestId("call-001");
        dto.setSenderMac(callerMac);
        dto.setNicknames(List.of("小兰"));
        service.prepareCall(dto);
        List<Map<String, String>> directTargets = List.of(
                Map.of("account_id", "20", "mac", firstMac, "nickname", "小蓝"),
                Map.of("account_id", "20", "mac", secondMac, "nickname", "小蓝"));
        verify(calls).createCall("call-001", "direct", "10", callerMac, "尾号为01的设备", directTargets);

        dto.setRequestId("call-002");
        dto.setNicknames(List.of("小兰", "土豆"));
        VoiceMsgPrepareSendVO result = service.prepareCall(dto);
        List<Map<String, String>> groupTargets = new ArrayList<>(directTargets);
        groupTargets.add(Map.of("account_id", "30", "mac", thirdMac, "nickname", "土豆"));
        verify(calls).createCall("call-002", "group", "10", callerMac, "尾号为01的设备", groupTargets);
        assertEquals("OK", result.getCode());
        assertEquals(Map.of("call_id", "call_001", "expires_at", "2026-12-14T11:00:30+08:00"), result.getData());
    }

    @Test
    void cleanupOnUnbindCallsRemoveFriendshipWithAccountAndUnbindMacOnly() {
        List<Map<String, Object>> removeBodies = new ArrayList<>();
        HttpExecutor executor = (method, uri, headers, body, timeout) -> {
            assertEquals("/v1/friendships/remove", uri.getPath());
            @SuppressWarnings("unchecked")
            Map<String, Object> map = (Map<String, Object>) body;
            removeBodies.add(map);
            return new RawHttpResponse(200, new HttpHeaders(), """
                    {"version":"1.0.0","request_id":"%s","code":"OK","message":"已清理这台设备的旧连接和授权。",
                     "data":{"account_id":"10","unbind_mac":"02:00:00:00:00:01","unbound":true}}
                    """.formatted(map.get("request_id")));
        };

        VoiceMsgClient client = new VoiceMsgClient(configuredParams(), objectMapper, executor, ms -> {});
        VoiceMsgServiceImpl service = new VoiceMsgServiceImpl(
                client, new NicknamePhoneticMatcher(), mock(DeviceService.class), mock(AgentService.class),
                objectMapper,
                mock(SysUserDao.class), mock(VoiceCallClient.class));

        service.cleanupOnUnbind(10L, "02:00:00:00:00:01");

        assertEquals(1, removeBodies.size());
        assertEquals("10", removeBodies.get(0).get("account_id"));
        assertEquals("02:00:00:00:00:01", removeBodies.get(0).get("unbind_mac"));
        assertFalse(removeBodies.get(0).containsKey("peer_account_id"));
    }

    @Test
    void bothVoiceUnbindAndConsoleUnbindInvokeVoiceMsgCleanupBeforeLocalDelete() {
        // 1. 验证智控台解绑入口 DeviceServiceImpl.unbindDevice
        DeviceDao deviceDao = mock(DeviceDao.class);
        RedisUtils redisUtils = mock(RedisUtils.class);
        DeviceAddressBookService addressBookService = mock(DeviceAddressBookService.class);
        VoiceMsgService voiceMsgService = mock(VoiceMsgService.class);

        DeviceEntity existing = device("dev-01", 88L, "02:00:00:00:00:09", "ag-09");
        when(deviceDao.selectById("dev-01")).thenReturn(existing);

        DeviceServiceImpl deviceService = new DeviceServiceImpl(
                deviceDao,
                mock(SysUserUtilService.class),
                mock(SysParamsService.class),
                redisUtils,
                mock(OtaReleaseService.class),
                addressBookService,
                mock(CellLocationService.class),
                mock(AgentDao.class));
        org.springframework.test.util.ReflectionTestUtils.setField(deviceService, "baseDao", deviceDao);
        deviceService.setVoiceMsgService(voiceMsgService);

        deviceService.unbindDevice(88L, "dev-01");
        verify(voiceMsgService).cleanupOnUnbind(88L, "02:00:00:00:00:09");
        verify(deviceDao).delete(any());

        // 2. 验证语音解绑入口 VoiceActivationService.unbind（当留言服务清理抛异常时不误删本地设备并回滚引导状态）
        DeviceService mockDeviceService = mock(DeviceService.class);
        SysParamsService sysParams = mock(SysParamsService.class);
        when(sysParams.getValue(eq("portal_lite.base_url"), eq(true))).thenReturn("http://127.0.0.1:5005");
        when(sysParams.getValue(eq("portal_lite.bind_token"), eq(true))).thenReturn("bind-tok");

        RestTemplate restTemplate = mock(RestTemplate.class);
        when(restTemplate.exchange(
                eq("http://127.0.0.1:5005/api/device/unbind"),
                eq(HttpMethod.POST),
                any(),
                eq(String.class)))
                .thenReturn(org.springframework.http.ResponseEntity.ok("{\"ok\":true,\"device_id\":\"d1\"}"));

        DeviceEntity voiceDev = device("dev-v1", 99L, "02:00:00:00:00:11", "ag-11");
        voiceDev.setOnboardingStatus(VoiceActivationService.ONBOARDING_SKILLS);
        when(mockDeviceService.getDeviceByMacAddress("02:00:00:00:00:11")).thenReturn(voiceDev);

        VoiceMsgService failingVoiceMsg = mock(VoiceMsgService.class);
        org.mockito.Mockito.doThrow(new RenException("留言服务连不上，请稍后再试"))
                .when(failingVoiceMsg).cleanupOnUnbind(99L, "02:00:00:00:00:11");

        VoiceActivationService voiceActivationService = new VoiceActivationService(
                mockDeviceService,
                mock(AgentService.class),
                mock(AgentTemplateService.class),
                mock(TimbreService.class),
                mock(AgentMcpAccessPointService.class),
                mock(VoiceSmsCodeService.class),
                mock(SmsGatewaySender.class),
                mock(SysUserService.class),
                sysParams,
                redisUtils,
                restTemplate,
                objectMapper);
        voiceActivationService.setVoiceMsgService(failingVoiceMsg);

        assertThrows(RenException.class, () -> voiceActivationService.unbind("02:00:00:00:00:11"));
        verify(mockDeviceService, never()).releaseActivatedDevice(any());
        assertEquals(VoiceActivationService.ONBOARDING_SKILLS, voiceDev.getOnboardingStatus());
    }
}
