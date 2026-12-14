package xiaozhi.modules.voicemsg.service;

import xiaozhi.modules.voicecall.dto.VoiceCallPrepareDTO;
import xiaozhi.modules.voicemsg.dto.VoiceMsgAddFriendsDTO;
import xiaozhi.modules.voicemsg.dto.VoiceMsgPrepareSendDTO;
import xiaozhi.modules.voicemsg.vo.VoiceMsgAddFriendsVO;
import xiaozhi.modules.voicemsg.vo.VoiceMsgPrepareSendVO;

/**
 * 好友关系与语音留言业务服务编排接口
 */
public interface VoiceMsgService {

    /**
     * 场景 1：根据设备上报的 MAC 列表建立好友关系，并生成播报结果。
     */
    VoiceMsgAddFriendsVO addFriends(VoiceMsgAddFriendsDTO dto);

    /**
     * 场景 2：根据口述目标昵称列表查询好友、同音匹配、汇总最新设备并申请留言发送批次。
     */
    VoiceMsgPrepareSendVO prepareSendMessage(VoiceMsgPrepareSendDTO dto);

    VoiceMsgPrepareSendVO prepareCall(VoiceCallPrepareDTO dto);

    VoiceMsgPrepareSendVO removeFriend(VoiceMsgPrepareSendDTO dto);

    /**
     * 场景 3：设备解绑时调用留言业务服务清理该设备的旧会话、音频授权和旧留言。
     */
    void cleanupOnUnbind(Long userId, String macAddress);
}
