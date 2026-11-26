-- 清空默认固件类型列表，仅保留 Xatom S3
-- dict_value 必须与设备 POST /ota/ 上报的 board.type 完全一致

DELETE FROM `sys_dict_data` WHERE `dict_type_id` = 101;

INSERT INTO `sys_dict_data` (`id`, `dict_type_id`, `dict_label`, `dict_value`, `remark`, `sort`, `creator`, `create_date`, `updater`, `update_date`)
VALUES (101001, 101, 'Xatom S3', 'xatom-s3', 'Xatom S3', 1, 1, NOW(), 1, NOW());
