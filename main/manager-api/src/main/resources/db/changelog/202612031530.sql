-- 自建小智设备播放网易云音乐。系统参数在管理台的服务端分组可编辑。

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 673, 'server.netease_audio.enabled', 'true', 'boolean', 1,
 '网易云设备播放总开关。设为 false 可停用管理台配置及本地回退。'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params` WHERE param_code = 'server.netease_audio.enabled' OR id = 673
);

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 674, 'server.netease_audio.url', '', 'string', 1,
 '网易云设备播放接口，例如 http://MCP机私网IP:5007/device/music。'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params` WHERE param_code = 'server.netease_audio.url' OR id = 674
);

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 675, 'server.netease_audio.token', '', 'string', 1,
 '网易云设备播放共享令牌，与 MCP 机 NCM_DEVICE_AUDIO_TOKEN 一致。'
WHERE NOT EXISTS (
    SELECT 1 FROM `sys_params` WHERE param_code = 'server.netease_audio.token' OR id = 675
);
