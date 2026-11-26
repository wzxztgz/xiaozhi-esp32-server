-- 将 Xatom S3 字典值对齐到设备实际上报的 board.type
UPDATE `sys_dict_data`
SET `dict_value` = 'my-custom-board',
    `remark` = 'Xatom S3（设备上报 board.type=my-custom-board）',
    `update_date` = NOW()
WHERE `dict_type_id` = 101 AND `dict_value` = 'xatom-s3';

-- 已投放发布单同步板型，避免设备因 type 不匹配拿不到升级
UPDATE `ai_ota_release`
SET `type` = 'my-custom-board',
    `update_date` = NOW()
WHERE `type` = 'xatom-s3';
