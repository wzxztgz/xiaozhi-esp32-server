-- OTA 平台级发布单与多账号受众表（保留 ai_ota 作历史只读，不再按板型覆盖写入）

CREATE TABLE IF NOT EXISTS `ai_ota_release` (
  `id` varchar(32) NOT NULL COMMENT '发布单ID',
  `release_name` varchar(128) NOT NULL COMMENT '发布名称',
  `type` varchar(50) NOT NULL COMMENT '固件类型/板型',
  `version` varchar(50) NOT NULL COMMENT '版本号',
  `firmware_path` varchar(255) NOT NULL COMMENT '本地固件路径',
  `size` bigint NOT NULL DEFAULT 0 COMMENT '文件大小(字节)',
  `sha256` varchar(64) NOT NULL COMMENT '文件SHA-256校验值',
  `source` varchar(32) NOT NULL DEFAULT 'upload' COMMENT '来源: upstream/upload',
  `source_url` varchar(512) DEFAULT NULL COMMENT '上游文件URL',
  `status` varchar(20) NOT NULL DEFAULT 'draft' COMMENT '状态: draft/published/paused/ended',
  `audience_type` varchar(20) NOT NULL DEFAULT 'all' COMMENT '受众类型: all/users',
  `remark` varchar(500) DEFAULT NULL COMMENT '备注/说明',
  `published_at` datetime DEFAULT NULL COMMENT '投放时间',
  `creator` bigint DEFAULT NULL COMMENT '创建者',
  `create_date` datetime DEFAULT NULL COMMENT '创建时间',
  `updater` bigint DEFAULT NULL COMMENT '更新者',
  `update_date` datetime DEFAULT NULL COMMENT '更新时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_ota_release_type_version` (`type`, `version`),
  KEY `idx_ota_release_type_status` (`type`, `status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='OTA固件发布单表';

CREATE TABLE IF NOT EXISTS `ai_ota_release_target` (
  `id` varchar(32) NOT NULL COMMENT '主键ID',
  `release_id` varchar(32) NOT NULL COMMENT '发布单ID',
  `user_id` bigint NOT NULL COMMENT '目标账号ID',
  `create_date` datetime DEFAULT NULL COMMENT '创建时间',
  PRIMARY KEY (`id`),
  UNIQUE KEY `uk_ota_release_target` (`release_id`, `user_id`),
  KEY `idx_ota_release_target_user` (`user_id`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='OTA固件发布单目标账号表';

INSERT INTO `sys_params` (id, param_code, param_value, value_type, param_type, remark)
SELECT 667, 'ota.upstream_manifest_url', '', 'string', 1, 'OTA上游固件清单地址(JSON)，配置后支持手动或定时同步生成发布草稿'
WHERE NOT EXISTS (SELECT 1 FROM `sys_params` WHERE param_code = 'ota.upstream_manifest_url' OR id = 667);
