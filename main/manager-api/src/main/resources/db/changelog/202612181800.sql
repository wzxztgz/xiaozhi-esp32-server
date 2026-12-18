UPDATE sys_params
SET remark = '语聊服务根地址，支持 HTTP 和 HTTPS，例如 http://192.168.1.20:8080'
WHERE param_code = 'voice_call.base_url'
  AND remark = '语聊服务 HTTPS 根地址，例如 https://call.example.com';
