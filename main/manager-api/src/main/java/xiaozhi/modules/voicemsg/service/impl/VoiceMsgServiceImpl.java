package xiaozhi.modules.voicemsg.service.impl;

import java.util.ArrayList;
import java.util.Collections;
import java.util.HashMap;
import java.util.LinkedHashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.UUID;

import org.apache.commons.lang3.StringUtils;
import org.springframework.stereotype.Service;

import com.baomidou.mybatisplus.core.toolkit.Wrappers;
import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;

import lombok.RequiredArgsConstructor;
import lombok.extern.slf4j.Slf4j;
import xiaozhi.common.exception.RenException;
import xiaozhi.modules.agent.entity.AgentEntity;
import xiaozhi.modules.agent.service.AgentService;
import xiaozhi.modules.agent.service.impl.AgentServiceImpl;
import xiaozhi.modules.device.entity.DeviceEntity;
import xiaozhi.modules.device.service.DeviceService;
import xiaozhi.modules.sys.dao.SysUserDao;
import xiaozhi.modules.sys.entity.SysUserEntity;
import xiaozhi.modules.voicecall.client.VoiceCallClient;
import xiaozhi.modules.voicecall.client.VoiceCallClient.CallResponse;
import xiaozhi.modules.voicecall.dto.VoiceCallPrepareDTO;
import xiaozhi.modules.voicemsg.client.VoiceMsgClient;
import xiaozhi.modules.voicemsg.client.VoiceMsgClient.VoiceMsgApiResponse;
import xiaozhi.modules.voicemsg.dto.VoiceMsgAddFriendsDTO;
import xiaozhi.modules.voicemsg.dto.VoiceMsgPrepareSendDTO;
import xiaozhi.modules.voicemsg.matcher.NicknamePhoneticMatcher;
import xiaozhi.modules.voicemsg.matcher.NicknamePhoneticMatcher.FriendCandidate;
import xiaozhi.modules.voicemsg.matcher.NicknamePhoneticMatcher.MatchResult;
import xiaozhi.modules.voicemsg.service.VoiceMsgService;
import xiaozhi.modules.voicemsg.vo.VoiceMsgAddFriendsVO;
import xiaozhi.modules.voicemsg.vo.VoiceMsgPrepareSendVO;

@Slf4j
@Service
@RequiredArgsConstructor
public class VoiceMsgServiceImpl implements VoiceMsgService {

    private static final int MAX_BATCH_TARGETS = 50;
    private static final Set<String> INTEGRATION_ERROR_CODES = Set.of(
            "BAD_REQUEST",
            "UNAUTHORIZED",
            "REQUEST_CONFLICT",
            "REQUEST_TOO_LARGE",
            "UNSUPPORTED_CONTENT_TYPE");

    private final VoiceMsgClient voiceMsgClient;
    private final NicknamePhoneticMatcher nicknameMatcher;
    private final DeviceService deviceService;
    private final AgentService agentService;
    private final ObjectMapper objectMapper;
    private final SysUserDao sysUserDao;
    private final VoiceCallClient voiceCallClient;

    private enum FriendOperation {
        MESSAGE, REMOVE, CALL
    }

    @Override
    public VoiceMsgAddFriendsVO addFriends(VoiceMsgAddFriendsDTO dto) {
        if (!voiceMsgClient.isEnabledAndConfigured()) {
            return buildAddFriendsVO("SERVICE_DISABLED", "留言功能暂未开启。", true, List.of());
        }

        String callerMac = VoiceMsgClient.normalizeMac(dto.getCallerMac());
        if (callerMac == null) {
            return buildAddFriendsVO("BAD_REQUEST", "", false, List.of());
        }

        DeviceEntity callerDevice = findDeviceByMac(callerMac);
        if (callerDevice == null || callerDevice.getUserId() == null) {
            return buildAddFriendsVO("CALLER_UNBOUND", "本机尚未绑定账号，暂时不能添加好友。", true, List.of());
        }
        String callerAccountId = String.valueOf(callerDevice.getUserId());

        List<String> targetMacs = new ArrayList<>();
        Set<String> seenMacs = new LinkedHashSet<>();
        if (dto.getMacs() != null) {
            for (String rawMac : dto.getMacs()) {
                String norm = VoiceMsgClient.normalizeMac(rawMac);
                if (norm != null && seenMacs.add(norm)) {
                    targetMacs.add(norm);
                }
            }
        }
        if (targetMacs.isEmpty()) {
            return buildAddFriendsVO("BAD_REQUEST", "", false, List.of());
        }

        Map<String, DeviceEntity> targetDeviceMap = mapDevicesByNormalizedMac(deviceService.listByMacAddresses(targetMacs));
        Set<String> agentIds = new LinkedHashSet<>();
        for (DeviceEntity dev : targetDeviceMap.values()) {
            if (StringUtils.isNotBlank(dev.getAgentId())) {
                agentIds.add(dev.getAgentId());
            }
        }
        Map<String, AgentEntity> agentMap = mapAgentsById(agentService.listByIds(agentIds));

        Map<String, PeerTarget> uniquePeers = new LinkedHashMap<>();
        List<Map<String, Object>> resultItems = new ArrayList<>();
        int unboundCount = 0;

        for (String mac : targetMacs) {
            DeviceEntity targetDev = targetDeviceMap.get(mac);
            if (targetDev == null || targetDev.getUserId() == null) {
                unboundCount++;
                Map<String, Object> item = new LinkedHashMap<>();
                item.put("mac", mac);
                item.put("code", "TARGET_UNBOUND");
                item.put("message", "目标设备尚未绑定账号。");
                resultItems.add(item);
                continue;
            }
            String peerAccountId = String.valueOf(targetDev.getUserId());
            String ownerTitle = AgentServiceImpl.resolveOwnerTitle(agentMap.get(targetDev.getAgentId()));
            String initialNickname = VoiceMsgClient.normalizeNicknameOrFallback(ownerTitle, mac);
            boolean hasOwnerTitle = StringUtils.isNotBlank(ownerTitle);

            PeerTarget existing = uniquePeers.get(peerAccountId);
            if (existing == null || (!existing.hasOwnerTitle() && hasOwnerTitle)) {
                uniquePeers.put(peerAccountId, new PeerTarget(peerAccountId, initialNickname, mac, hasOwnerTitle));
            }
        }

        if (uniquePeers.isEmpty()) {
            return buildAddFriendsVO("TARGET_UNBOUND", "未找到可添加的已绑定设备。", true, resultItems);
        }

        List<String> addedNames = new ArrayList<>();
        List<String> alreadyFriendsNames = new ArrayList<>();
        String singleBroadcastMsg = null;
        boolean allReplayed = true;
        boolean anySelf = false;
        boolean anyUncertain = false;
        boolean anyIntegrationError = false;
        String lastFailureMsg = null;

        int index = 0;
        int totalPeers = uniquePeers.size();
        for (PeerTarget peer : uniquePeers.values()) {
            index++;
            String reqId = buildSubRequestId(dto.getRequestId(), "friend-add", index, totalPeers);
            VoiceMsgApiResponse resp;
            try {
                resp = voiceMsgClient.addFriendship(reqId, callerAccountId, peer.accountId(), peer.nickname());
            } catch (RenException e) {
                log.warn("addFriendship config error: {}", e.getMessage());
                return buildAddFriendsVO("CONFIG_ERROR", "", false, resultItems);
            }

            if (!resp.idempotentReplayed()) {
                allReplayed = false;
            }

            Map<String, Object> item = new LinkedHashMap<>();
            item.put("peer_account_id", peer.accountId());
            item.put("mac", peer.mac());
            item.put("nickname", peer.nickname());
            item.put("code", resp.code());
            item.put("message", resp.message());

            if (resp.isOk()) {
                String status = resp.data() != null ? resp.data().path("status").asText("ADDED") : "ADDED";
                item.put("status", status);
                if ("ALREADY_FRIENDS".equals(status)) {
                    alreadyFriendsNames.add(peer.nickname());
                    singleBroadcastMsg = StringUtils.defaultIfBlank(
                            resp.message(), peer.nickname() + "已经是你的好友了。");
                } else {
                    addedNames.add(peer.nickname());
                    singleBroadcastMsg = StringUtils.defaultIfBlank(
                            resp.message(), "你已添加" + peer.nickname() + "为好友。");
                }
            } else if ("SELF".equals(resp.code())) {
                anySelf = true;
                singleBroadcastMsg = StringUtils.defaultIfBlank(resp.message(), "不能加自己为好友。");
            } else if (resp.uncertain()) {
                anyUncertain = true;
            } else if (INTEGRATION_ERROR_CODES.contains(resp.code())) {
                anyIntegrationError = true;
            } else {
                lastFailureMsg = resp.message();
            }
            resultItems.add(item);
        }

        if (allReplayed) {
            return buildAddFriendsVO("OK", "", false, resultItems);
        }

        if (totalPeers == 1 && unboundCount == 0) {
            if (singleBroadcastMsg != null) {
                String finalCode = addedNames.isEmpty() && alreadyFriendsNames.isEmpty() ? "SELF" : "OK";
                return buildAddFriendsVO(finalCode, singleBroadcastMsg, true, resultItems);
            }
            if (anyUncertain) {
                return buildAddFriendsVO("COMMIT_UNCERTAIN", "现在还确认不了结果。", true, resultItems);
            }
            if (anyIntegrationError) {
                return buildAddFriendsVO("INTEGRATION_ERROR", "", false, resultItems);
            }
            return buildAddFriendsVO("FAILED",
                    StringUtils.defaultIfBlank(lastFailureMsg, "添加好友失败，请稍后再试。"), true, resultItems);
        }

        String mergedMessage = composeMultiFriendAddMessage(
                addedNames, alreadyFriendsNames, anySelf, anyUncertain, lastFailureMsg);
        if (StringUtils.isBlank(mergedMessage) && anyIntegrationError) {
            return buildAddFriendsVO("INTEGRATION_ERROR", "", false, resultItems);
        }
        String overallCode = (!addedNames.isEmpty() || !alreadyFriendsNames.isEmpty()) ? "OK"
                : (anyUncertain ? "COMMIT_UNCERTAIN" : (anySelf ? "SELF" : "FAILED"));
        return buildAddFriendsVO(
                overallCode,
                StringUtils.defaultIfBlank(mergedMessage, "添加好友失败，请稍后再试。"),
                true,
                resultItems);
    }

    @Override
    public VoiceMsgPrepareSendVO prepareSendMessage(VoiceMsgPrepareSendDTO dto) {
        return resolveFriends(dto, FriendOperation.MESSAGE, null);
    }

    @Override
    public VoiceMsgPrepareSendVO prepareCall(VoiceCallPrepareDTO dto) {
        if (!voiceCallClient.isEnabled()) {
            return buildPrepareVO("SERVICE_DISABLED", "语聊功能暂未开启。", true, null);
        }
        return resolveFriends(dto, FriendOperation.CALL, dto.getRequestId());
    }

    @Override
    public VoiceMsgPrepareSendVO removeFriend(VoiceMsgPrepareSendDTO dto) {
        return resolveFriends(dto, FriendOperation.REMOVE, null);
    }

    private VoiceMsgPrepareSendVO resolveFriends(VoiceMsgPrepareSendDTO dto, FriendOperation operation,
            String callRequestId) {
        boolean remove = operation == FriendOperation.REMOVE;
        boolean call = operation == FriendOperation.CALL;
        if (!call && !voiceMsgClient.isEnabledAndConfigured()) {
            return buildPrepareVO("SERVICE_DISABLED", "留言功能暂未开启。", true, null);
        }

        String senderMac = VoiceMsgClient.normalizeMac(dto.getSenderMac());
        if (senderMac == null) {
            return buildPrepareVO("BAD_REQUEST", "无法识别当前设备信息。", true, null);
        }

        DeviceEntity senderDevice = findDeviceByMac(senderMac);
        if (senderDevice == null || senderDevice.getUserId() == null) {
            return buildPrepareVO("SENDER_UNBOUND",
                    switch (operation) {
                        case CALL -> "本机尚未绑定账号，暂时不能呼叫好友。";
                        case REMOVE -> "本机尚未绑定账号，暂时不能删除好友。";
                        case MESSAGE -> "本机尚未绑定账号，暂时不能发留言。";
                    }, true, null);
        }
        String senderAccountId = String.valueOf(senderDevice.getUserId());

        List<String> queryNicknames = sanitizeNicknameList(dto.getNicknames());
        if (remove && queryNicknames.size() != 1) {
            return buildPrepareVO("BAD_REQUEST", "请告诉我一位要删除的好友。", true, null);
        }
        if (queryNicknames.isEmpty()) {
            return buildPrepareVO("BAD_REQUEST",
                    call ? "请告诉我要呼叫哪位好友。" : "请告诉我要给哪位好友发留言。", true, null);
        }
        Map<String, String> selectedAccounts = dto.getSelectedAccounts();
        if (selectedAccounts != null && (!senderAccountId.equals(dto.getConfirmedSenderAccountId())
                || !selectedAccounts.keySet().equals(new LinkedHashSet<>(queryNicknames)))) {
            return selectionChanged();
        }

        VoiceMsgApiResponse listResp;
        String unavailableMessage = call ? "暂时无法查询好友，请稍后再试。" : "留言服务暂不可用，请稍后再试。";
        String noFriendsMessage = switch (operation) {
            case CALL -> "你还没有添加好友，暂时不能呼叫。";
            case REMOVE -> "你还没有添加好友。";
            case MESSAGE -> "你还没有添加好友，暂时不能发留言。";
        };
        try {
            listResp = voiceMsgClient.listFriendships(null, senderAccountId);
        } catch (RenException e) {
            log.warn("listFriendships config error: {}", e.getMessage());
            return buildPrepareVO("CONFIG_ERROR", unavailableMessage, true, null);
        }

        if (!listResp.isOk()) {
            if (listResp.uncertain()) {
                return buildPrepareVO("COMMIT_UNCERTAIN", "现在还确认不了结果。", true, null);
            }
            return buildPrepareVO(listResp.code(), unavailableMessage, true, null);
        }

        JsonNode friendsNode = listResp.data() != null ? listResp.data().path("friends") : null;
        if (friendsNode == null || !friendsNode.isArray() || friendsNode.isEmpty()) {
            return buildPrepareVO("NO_FRIENDS", noFriendsMessage, true, null);
        }

        List<FriendEntry> friendEntries = new ArrayList<>();
        Set<Long> friendUserIds = new LinkedHashSet<>();
        for (JsonNode item : friendsNode) {
            String accId = item.path("account_id").asText(null);
            if (StringUtils.isBlank(accId)) {
                continue;
            }
            String initNick = item.has("nickname_at_friendship_creation")
                    && !item.get("nickname_at_friendship_creation").isNull()
                            ? item.get("nickname_at_friendship_creation").asText(null)
                            : null;
            Long uid = parseLongOrNull(accId);
            if (uid != null) {
                friendUserIds.add(uid);
            }
            friendEntries.add(new FriendEntry(accId, uid, initNick));
        }

        if (friendEntries.isEmpty()) {
            return buildPrepareVO("NO_FRIENDS", noFriendsMessage, true, null);
        }

        // 批量查出所有好友名下当前绑定的全部最新设备及智能体最新 owner_title
        List<DeviceEntity> allFriendDevices = deviceService.listByUserIds(friendUserIds);
        List<AgentEntity> userAgents = agentService.listByUserIds(friendUserIds);

        Set<String> extraAgentIds = new LinkedHashSet<>();
        Map<String, AgentEntity> agentById = mapAgentsById(userAgents);
        for (DeviceEntity dev : allFriendDevices) {
            if (StringUtils.isNotBlank(dev.getAgentId()) && !agentById.containsKey(dev.getAgentId())) {
                extraAgentIds.add(dev.getAgentId());
            }
        }
        if (!extraAgentIds.isEmpty()) {
            for (AgentEntity extra : agentService.listByIds(extraAgentIds)) {
                agentById.put(extra.getId(), extra);
            }
        }

        Map<Long, List<DeviceEntity>> devicesByUser = new HashMap<>();
        for (DeviceEntity dev : allFriendDevices) {
            if (dev.getUserId() != null) {
                devicesByUser.computeIfAbsent(dev.getUserId(), ignored -> new ArrayList<>()).add(dev);
            }
        }
        Map<Long, List<AgentEntity>> agentsByUser = new HashMap<>();
        for (AgentEntity agent : userAgents) {
            if (agent.getUserId() != null) {
                agentsByUser.computeIfAbsent(agent.getUserId(), ignored -> new ArrayList<>()).add(agent);
            }
        }

        Map<String, List<String>> validMacsByAccount = new HashMap<>();
        List<FriendCandidate> candidates = new ArrayList<>(friendEntries.size());
        for (FriendEntry fe : friendEntries) {
            List<String> receiverMacs = new ArrayList<>();
            Set<String> seenReceiverMacs = new LinkedHashSet<>();
            List<String> latestNicknames = new ArrayList<>();
            Set<String> seenTitles = new LinkedHashSet<>();

            if (fe.userId() != null) {
                for (DeviceEntity dev : devicesByUser.getOrDefault(fe.userId(), List.of())) {
                    String normMac = VoiceMsgClient.normalizeMac(dev.getMacAddress());
                    if (normMac != null && seenReceiverMacs.add(normMac)) {
                        receiverMacs.add(normMac);
                    }
                    AgentEntity boundAgent = agentById.get(dev.getAgentId());
                    String title = AgentServiceImpl.resolveOwnerTitle(boundAgent);
                    if (StringUtils.isNotBlank(title) && seenTitles.add(title.trim())) {
                        latestNicknames.add(title.trim());
                    }
                }
                for (AgentEntity ag : agentsByUser.getOrDefault(fe.userId(), List.of())) {
                    String title = AgentServiceImpl.resolveOwnerTitle(ag);
                    if (StringUtils.isNotBlank(title) && seenTitles.add(title.trim())) {
                        latestNicknames.add(title.trim());
                    }
                }
            }

            validMacsByAccount.put(fe.accountId(), receiverMacs);
            candidates.add(new FriendCandidate(fe.accountId(), fe.initialNickname(), latestNicknames));
        }

        Map<String, String> matchedFriends = new LinkedHashMap<>();
        Set<String> noDeviceNames = new LinkedHashSet<>();
        Set<String> unmatchedNames = new LinkedHashSet<>();
        Map<String, List<MatchResult>> pending = new LinkedHashMap<>();
        Map<String, String> resolved = new LinkedHashMap<>();

        for (String queryName : queryNicknames) {
            String selected = selectedAccounts == null ? null : selectedAccounts.get(queryName);
            if ("".equals(selected) && !remove) {
                unmatchedNames.add(queryName);
                continue;
            }
            List<MatchResult> matches = nicknameMatcher.matchRecipients(queryName, candidates);
            if (selectedAccounts != null) {
                matches = matches.stream().filter(match -> match.accountId().equals(selected)).toList();
                if (matches.isEmpty()) {
                    return selectionChanged();
                }
            }
            if (matches.isEmpty()) {
                unmatchedNames.add(queryName);
                resolved.put(queryName, "");
                continue;
            }
            if (selectedAccounts == null && (matches.size() > 1 || remove)) {
                pending.put(queryName, matches);
                continue;
            }
            MatchResult match = matches.get(0);
            resolved.put(queryName, match.accountId());
            if (remove) {
                return removeMatchedFriend(senderAccountId, match);
            }
            List<String> macs = validMacsByAccount.getOrDefault(match.accountId(), List.of());
            if (macs.isEmpty()) {
                noDeviceNames.add(match.displayNickname());
            } else {
                matchedFriends.putIfAbsent(match.accountId(), match.displayNickname());
            }
        }

        if (!pending.isEmpty()) {
            return requestConfirmation(senderAccountId, resolved, pending);
        }

        if (matchedFriends.isEmpty()) {
            return buildPrepareVO(
                    "NO_MATCHED_TARGETS",
                    composeLocalNoTargetMessage(unmatchedNames, noDeviceNames, call),
                    true,
                    null);
        }

        if (call) {
            return submitCall(callRequestId, senderAccountId, senderMac, senderDevice,
                    matchedFriends, validMacsByAccount);
        }

        List<Map<String, String>> targets = new ArrayList<>();
        Set<String> targetKeys = new LinkedHashSet<>();
        for (String peerAccId : matchedFriends.keySet()) {
            for (String mac : validMacsByAccount.getOrDefault(peerAccId, List.of())) {
                if (targetKeys.add(peerAccId + "|" + mac)) {
                    Map<String, String> target = new LinkedHashMap<>();
                    target.put("account_id", peerAccId);
                    target.put("receiver_mac", mac);
                    targets.add(target);
                }
            }
        }

        if (targets.size() > MAX_BATCH_TARGETS) {
            return buildPrepareVO(
                    "TOO_MANY_TARGETS",
                    "一次最多只能向50台设备发送留言，请减少接收人后再试。",
                    true,
                    null);
        }

        String senderNickname = VoiceMsgClient.normalizeNicknameOrFallback(ownerTitle(senderDevice), senderMac);
        VoiceMsgApiResponse batchResp = voiceMsgClient.createMessageBatch(
                null, senderAccountId, senderMac, senderNickname, targets);

        if (batchResp.isOk() && batchResp.data() != null && batchResp.data().has("upload")) {
            Map<String, Object> dataMap = objectMapper.convertValue(
                    batchResp.data(), new TypeReference<LinkedHashMap<String, Object>>() {});
            String broadcastMsg = composeBatchSuccessMessage(
                    batchResp, matchedFriends, unmatchedNames, noDeviceNames);
            return buildPrepareVO("OK", broadcastMsg, true, dataMap);
        }

        if ("NO_VALID_TARGETS".equals(batchResp.code())) {
            String msg = StringUtils.defaultIfBlank(batchResp.message(), "你的留言暂时发不出去。");
            return buildPrepareVO("NO_VALID_TARGETS", msg, true, null);
        }

        if (batchResp.uncertain()) {
            return buildPrepareVO("COMMIT_UNCERTAIN", "现在还确认不了结果。", true, null);
        }

        return buildPrepareVO(batchResp.code(), "留言服务暂不可用，请稍后再试。", true, null);
    }

    private VoiceMsgPrepareSendVO submitCall(String requestId, String senderAccountId, String senderMac,
            DeviceEntity senderDevice, Map<String, String> matchedFriends, Map<String, List<String>> macsByAccount) {
        List<Map<String, String>> targets = new ArrayList<>();
        Map<String, String> accountsByMac = new HashMap<>();
        accountsByMac.put(senderMac, senderAccountId);
        for (Map.Entry<String, String> friend : matchedFriends.entrySet()) {
            String accountId = friend.getKey();
            List<String> macs = macsByAccount.get(accountId).stream().sorted().toList();
            String nickname = normalizeCallNickname(friend.getValue(), macs.get(0));
            for (String mac : macs) {
                String existingAccount = accountsByMac.putIfAbsent(mac, accountId);
                if (existingAccount != null && !existingAccount.equals(accountId)) {
                    return buildPrepareVO("BAD_REQUEST", "好友的设备归属有冲突，暂时无法呼叫。", true, null);
                }
                targets.add(Map.of("account_id", accountId, "mac", mac, "nickname", nickname));
            }
        }
        if (targets.size() > MAX_BATCH_TARGETS) {
            return buildPrepareVO("TOO_MANY_TARGETS", "一次最多呼叫50台设备，请减少呼叫人数后再试。", true, null);
        }

        String mode = matchedFriends.size() == 1 ? "direct" : "group";
        String nickname = normalizeCallNickname(ownerTitle(senderDevice), senderMac);
        CallResponse response = voiceCallClient.createCall(requestId, mode, senderAccountId, senderMac, nickname, targets);
        if ("OK".equals(response.code())) {
            JsonNode data = response.data();
            return buildPrepareVO("OK", StringUtils.defaultIfBlank(response.message(), "正在等待对方接听。"),
                    true, Map.of("call_id", data.path("call_id").asText(),
                            "expires_at", data.path("expires_at").asText()));
        }
        if ("NO_REACHABLE_TARGETS".equals(response.code())) {
            List<Map<String, String>> results = new ArrayList<>();
            if (response.data() != null && response.data().path("results").isArray()) {
                for (JsonNode item : response.data().path("results")) {
                    results.add(Map.of("account_id", item.path("account_id").asText(""),
                            "mac", item.path("mac").asText(""), "code", item.path("code").asText(""),
                            "message", item.path("message").asText("")));
                }
            }
            return buildPrepareVO(response.code(),
                    StringUtils.defaultIfBlank(response.message(), "当前没有可接听的设备。"),
                    true, Map.of("results", results));
        }
        String message = switch (response.code()) {
            case "CALLER_NOT_READY" -> "本机语聊连接尚未就绪，请稍后再试。";
            case "CALLER_BUSY" -> "本机正在通话中。";
            case "COMMIT_UNCERTAIN" -> "现在还确认不了呼叫结果。";
            case "CONFIG_ERROR" -> "语聊服务配置有误，请联系管理员。";
            case "UNAUTHORIZED" -> "语聊服务鉴权失败，请联系管理员。";
            case "UPSTREAM_NOT_FOUND" -> "语聊呼叫接口地址有误，请联系管理员。";
            case "RATE_LIMITED" -> "呼叫太频繁了，请稍后再试。";
            case "REQUEST_CONFLICT" -> "本次呼叫信息已变更，请重新发起呼叫。";
            default -> "语聊服务暂不可用，请稍后再试。";
        };
        return buildPrepareVO(response.code(), message, true, null);
    }

    private String ownerTitle(DeviceEntity device) {
        if (StringUtils.isBlank(device.getAgentId())) {
            return null;
        }
        List<AgentEntity> agents = agentService.listByIds(List.of(device.getAgentId()));
        return agents.isEmpty() ? null : AgentServiceImpl.resolveOwnerTitle(agents.get(0));
    }

    private static String normalizeCallNickname(String nickname, String mac) {
        String cleaned = nickname == null ? null : nickname.replaceAll("\\p{Cc}", "");
        String normalized = VoiceMsgClient.normalizeNicknameOrFallback(cleaned, mac);
        return normalized.codePoints().allMatch(cp -> Character.isWhitespace(cp) || Character.isSpaceChar(cp))
                ? VoiceMsgClient.formatMacFallbackNickname(mac)
                : normalized;
    }

    private VoiceMsgPrepareSendVO requestConfirmation(
            String senderAccountId, Map<String, String> resolved, Map<String, List<MatchResult>> pending) {
        Set<Long> userIds = new LinkedHashSet<>();
        for (List<MatchResult> matches : pending.values()) {
            if (matches.size() > 1) {
                for (MatchResult match : matches) {
                    Long userId = parseLongOrNull(match.accountId());
                    if (userId != null) {
                        userIds.add(userId);
                    }
                }
            }
        }
        Map<String, String> suffixes = new HashMap<>();
        if (!userIds.isEmpty()) {
            for (SysUserEntity user : sysUserDao.selectList(Wrappers.<SysUserEntity>lambdaQuery()
                    .select(SysUserEntity::getId, SysUserEntity::getMobile).in(SysUserEntity::getId, userIds))) {
                String mobile = StringUtils.trimToEmpty(user.getMobile());
                if (mobile.matches("\\+?[0-9]{4,}")) {
                    suffixes.put(String.valueOf(user.getId()), mobile.substring(mobile.length() - 4));
                }
            }
        }
        Map<String, List<Map<String, String>>> choices = new LinkedHashMap<>();
        pending.forEach((query, matches) -> choices.put(query, matches.stream().map(match -> Map.of(
                "accountId", match.accountId(),
                "nickname", match.displayNickname(),
                "phoneSuffix", suffixes.getOrDefault(match.accountId(), ""))).toList()));
        return buildPrepareVO("CONFIRM_REQUIRED", "请确认要操作的好友。", true,
                Map.of("senderAccountId", senderAccountId, "resolved", resolved, "choices", choices));
    }

    private static VoiceMsgPrepareSendVO selectionChanged() {
        return buildPrepareVO("SELECTION_CHANGED", "好友信息有变化，请重新发起操作。", true, null);
    }

    private VoiceMsgPrepareSendVO removeMatchedFriend(String senderAccountId, MatchResult match) {
        VoiceMsgApiResponse response = voiceMsgClient.removeFriendship(null, senderAccountId, match.accountId(), null);
        if (response.isOk()) {
            return buildPrepareVO("OK", "已将" + match.displayNickname() + "从你的好友列表移除。", true, null);
        }
        if ("NOT_FRIENDS".equals(response.code())) {
            return buildPrepareVO("NOT_FRIENDS", "对方已经不在你的好友列表里了。", true, null);
        }
        if (response.uncertain()) {
            return buildPrepareVO("COMMIT_UNCERTAIN", "现在还确认不了删除结果。", true, null);
        }
        return buildPrepareVO(response.code(), "暂时无法删除好友，请稍后再试。", true, null);
    }

    @Override
    public void cleanupOnUnbind(Long userId, String macAddress) {
        if (!voiceMsgClient.isEnabledAndConfigured()) {
            log.debug("voice_msg not enabled/configured, skip unbind cleanup: mac={}", macAddress);
            return;
        }
        if (userId == null || StringUtils.isBlank(macAddress)) {
            return;
        }
        String normalizedMac = VoiceMsgClient.normalizeMac(macAddress);
        if (normalizedMac == null) {
            log.warn("skip voice_msg unbind cleanup due to invalid mac={}", macAddress);
            return;
        }

        String requestId = "unbind-" + UUID.randomUUID().toString().replace("-", "");
        VoiceMsgApiResponse resp = voiceMsgClient.removeFriendship(
                requestId, String.valueOf(userId), null, normalizedMac);

        if (resp.isOk()) {
            log.info("voice_msg unbind cleanup succeeded: userId={} mac={}", userId, normalizedMac);
            return;
        }

        if ("UNAUTHORIZED".equals(resp.code())) {
            throw new RenException("留言服务口令错误");
        }
        if ("RATE_LIMITED".equals(resp.code())) {
            throw new RenException("操作太频繁，请稍后再试");
        }
        if (resp.uncertain() || "SERVICE_UNAVAILABLE".equals(resp.code())) {
            throw new RenException("留言服务连不上，请稍后再试");
        }
        throw new RenException("留言服务解绑清理失败");
    }

    private String composeMultiFriendAddMessage(
            List<String> addedNames,
            List<String> alreadyFriendsNames,
            boolean anySelf,
            boolean anyUncertain,
            String lastFailureMsg) {
        StringBuilder sb = new StringBuilder();
        if (!addedNames.isEmpty()) {
            sb.append("你已添加").append(formatGroupedNicknames(addedNames)).append("为好友。");
        }
        if (!alreadyFriendsNames.isEmpty()) {
            Set<String> uniqueAlready = new LinkedHashSet<>(alreadyFriendsNames);
            sb.append(String.join("、", uniqueAlready)).append("已经是你的好友了。");
        }
        if (sb.length() == 0) {
            if (anySelf) {
                return "不能加自己为好友。";
            }
            if (anyUncertain) {
                return "现在还确认不了结果。";
            }
            return lastFailureMsg;
        }
        return sb.toString();
    }

    private static String formatGroupedNicknames(List<String> names) {
        Map<String, Integer> counts = new LinkedHashMap<>();
        for (String name : names) {
            counts.merge(name, 1, Integer::sum);
        }
        List<String> parts = new ArrayList<>(counts.size());
        for (Map.Entry<String, Integer> entry : counts.entrySet()) {
            int count = entry.getValue();
            if (count <= 1) {
                parts.add(entry.getKey());
            } else {
                parts.add(toChineseCount(count) + "位昵称为" + entry.getKey() + "的好友");
            }
        }
        if (parts.size() == 1 && counts.values().iterator().next() > 1) {
            // 避免生成 "你已添加两位昵称为小蓝的好友为好友。"
            int count = counts.values().iterator().next();
            String name = counts.keySet().iterator().next();
            return toChineseCount(count) + "位昵称为" + name + "的用户";
        }
        return String.join("、", parts);
    }

    private String composeBatchSuccessMessage(
            VoiceMsgApiResponse batchResp,
            Map<String, String> matchedFriends,
            Set<String> unmatchedNames,
            Set<String> noDeviceNames) {
        JsonNode resultsNode = batchResp.data().path("results");
        Map<String, int[]> countsByAccount = new LinkedHashMap<>();
        for (String accId : matchedFriends.keySet()) {
            countsByAccount.put(accId, new int[] { 0, 0 }); // [total, passed]
        }
        if (resultsNode != null && resultsNode.isArray()) {
            for (JsonNode r : resultsNode) {
                String accId = r.path("account_id").asText("");
                int[] counters = countsByAccount.computeIfAbsent(accId, ignored -> new int[] { 0, 0 });
                counters[0]++;
                if ("pending".equals(r.path("status").asText()) || "OK".equals(r.path("code").asText())) {
                    counters[1]++;
                }
            }
        }

        List<String> passedFriendNames = new ArrayList<>();
        List<String> partialDeviceNames = new ArrayList<>();
        List<String> failedFriendNames = new ArrayList<>();

        for (Map.Entry<String, int[]> entry : countsByAccount.entrySet()) {
            String display = matchedFriends.getOrDefault(entry.getKey(), "对方");
            int total = entry.getValue()[0];
            int passed = entry.getValue()[1];
            if (total > 0 && passed == total) {
                passedFriendNames.add(display);
            } else if (passed > 0) {
                passedFriendNames.add(display);
                partialDeviceNames.add(display);
            } else if (total > 0) {
                failedFriendNames.add(display);
            }
        }

        boolean allClean = partialDeviceNames.isEmpty()
                && failedFriendNames.isEmpty()
                && unmatchedNames.isEmpty()
                && noDeviceNames.isEmpty();
        if (allClean) {
            return StringUtils.defaultIfBlank(batchResp.message(), "你可以发送这条留言了。");
        }

        // 若本地没有过滤掉任何昵称，也没有部分设备失败，且留言服务已生成非匿名完整提示，优先使用响应 message
        if (unmatchedNames.isEmpty()
                && noDeviceNames.isEmpty()
                && partialDeviceNames.isEmpty()
                && StringUtils.isNotBlank(batchResp.message())
                && !batchResp.message().contains("接收方")
                && !batchResp.message().contains("有一位")) {
            return batchResp.message();
        }

        StringBuilder sb = new StringBuilder();
        if (!passedFriendNames.isEmpty()) {
            sb.append("可以给").append(String.join("、", passedFriendNames)).append("留言。");
        } else {
            sb.append("你可以发送这条留言了。");
        }
        if (!partialDeviceNames.isEmpty()) {
            sb.append(String.join("、", partialDeviceNames)).append("只有部分设备能接收这条留言。");
        }
        Set<String> allUnavailable = new LinkedHashSet<>(failedFriendNames);
        allUnavailable.addAll(noDeviceNames);
        if (!allUnavailable.isEmpty()) {
            sb.append(String.join("、", allUnavailable)).append("这次收不到。");
        }
        if (!unmatchedNames.isEmpty()) {
            sb.append("没有在你的好友里找到").append(String.join("、", unmatchedNames)).append("。");
        }
        return sb.toString();
    }

    private static String composeLocalNoTargetMessage(Set<String> unmatchedNames, Set<String> noDeviceNames,
            boolean call) {
        StringBuilder sb = new StringBuilder();
        if (!unmatchedNames.isEmpty()) {
            sb.append("没有在你的好友里找到").append(String.join("、", unmatchedNames)).append("。");
        }
        if (!noDeviceNames.isEmpty()) {
            sb.append(String.join("、", noDeviceNames))
                    .append(call ? "当前没有可用设备，暂时无法呼叫。" : "当前没有可用设备，暂时无法发送留言。");
        }
        return sb.length() > 0 ? sb.toString() : call ? "暂时无法呼叫。" : "你的留言暂时发不出去。";
    }

    private DeviceEntity findDeviceByMac(String normalizedMac) {
        List<DeviceEntity> list = deviceService.listByMacAddresses(List.of(normalizedMac));
        return list.isEmpty() ? null : list.get(0);
    }

    private static Map<String, DeviceEntity> mapDevicesByNormalizedMac(List<DeviceEntity> devices) {
        if (devices == null || devices.isEmpty()) {
            return Collections.emptyMap();
        }
        Map<String, DeviceEntity> map = new LinkedHashMap<>();
        for (DeviceEntity dev : devices) {
            String norm = VoiceMsgClient.normalizeMac(dev.getMacAddress());
            if (norm != null) {
                map.putIfAbsent(norm, dev);
            }
        }
        return map;
    }

    private static Map<String, AgentEntity> mapAgentsById(List<AgentEntity> agents) {
        if (agents == null || agents.isEmpty()) {
            return new HashMap<>();
        }
        Map<String, AgentEntity> map = new HashMap<>(agents.size());
        for (AgentEntity agent : agents) {
            if (agent != null && StringUtils.isNotBlank(agent.getId())) {
                map.put(agent.getId(), agent);
            }
        }
        return map;
    }

    private static List<String> sanitizeNicknameList(List<String> rawList) {
        if (rawList == null || rawList.isEmpty()) {
            return List.of();
        }
        List<String> result = new ArrayList<>();
        Set<String> seen = new LinkedHashSet<>();
        for (String item : rawList) {
            if (StringUtils.isNotBlank(item)) {
                String cleaned = item.replaceAll("\\p{Cntrl}+", "").trim();
                if (!cleaned.isEmpty() && seen.add(cleaned)) {
                    result.add(cleaned);
                }
            }
        }
        return result;
    }

    private static String buildSubRequestId(String baseRequestId, String prefix, int index, int total) {
        if (StringUtils.isBlank(baseRequestId)) {
            return VoiceMsgClient.normalizeOrGenerateRequestId(null, prefix);
        }
        String safeBase = VoiceMsgClient.normalizeOrGenerateRequestId(baseRequestId, prefix);
        if (total <= 1) {
            return safeBase;
        }
        String suffix = "-" + index;
        if (safeBase.length() + suffix.length() > 80) {
            safeBase = safeBase.substring(0, 80 - suffix.length());
        }
        return safeBase + suffix;
    }

    private static Long parseLongOrNull(String val) {
        try {
            return Long.valueOf(val.trim());
        } catch (Exception e) {
            return null;
        }
    }

    private static String toChineseCount(int count) {
        return switch (count) {
            case 2 -> "两";
            case 3 -> "三";
            case 4 -> "四";
            case 5 -> "五";
            case 6 -> "六";
            case 7 -> "七";
            case 8 -> "八";
            case 9 -> "九";
            case 10 -> "十";
            default -> String.valueOf(count);
        };
    }

    private static VoiceMsgAddFriendsVO buildAddFriendsVO(
            String code, String message, boolean shouldBroadcast, List<Map<String, Object>> results) {
        VoiceMsgAddFriendsVO vo = new VoiceMsgAddFriendsVO();
        vo.setCode(code);
        vo.setMessage(message);
        vo.setShouldBroadcast(shouldBroadcast && StringUtils.isNotBlank(message));
        vo.setResults(results);
        return vo;
    }

    private static VoiceMsgPrepareSendVO buildPrepareVO(
            String code, String message, boolean shouldBroadcast, Map<String, Object> data) {
        VoiceMsgPrepareSendVO vo = new VoiceMsgPrepareSendVO();
        vo.setCode(code);
        vo.setMessage(message);
        vo.setShouldBroadcast(shouldBroadcast && StringUtils.isNotBlank(message));
        vo.setData(data);
        return vo;
    }

    private record PeerTarget(String accountId, String nickname, String mac, boolean hasOwnerTitle) {
    }

    private record FriendEntry(String accountId, Long userId, String initialNickname) {
    }
}
