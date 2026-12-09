import json
import tempfile

import aiohttp

MAX_AUDIO_BYTES = 24_000 * 2 * 600 + 44


_ERROR_DETAILS = {
    "device_audio_disabled": "MCP 容器未配置 NCM_DEVICE_AUDIO_TOKEN",
    "unauthorized": "两个服务的设备播放令牌不一致",
    "track_unavailable": "网易云搜索结果中没有同时带可用加密 ID 和原始 ID 的歌曲",
    "search_output_unrecognized": "ncm-cli 搜索未返回可解析的 JSON",
    "player_busy": "网易云播放器正在准备另一首歌",
    "audio_decode_timeout": "网易云播放器准备音频超时",
    "audio_decode_failed": "网易云播放器解码失败",
    "CLI_NOT_FOUND": "MCP 容器找不到 ncm-cli",
    "CLI_FAILED": "ncm-cli 调用失败，详见 MCP 容器日志",
    "CLI_TIMEOUT": "ncm-cli 调用超时",
}


def _error_text(payload):
    if not isinstance(payload, dict):
        return None
    error = payload.get("error")
    if isinstance(error, str) and error.strip():
        return error.strip()
    if isinstance(error, dict):
        message = error.get("message")
        if isinstance(message, str) and message.strip():
            return message.strip()
    message = payload.get("message")
    if isinstance(message, str) and message.strip():
        return message.strip()
    return None


async def _http_error(response):
    raw_body = await response.content.read(4096)
    payload = None
    try:
        payload = json.loads(raw_body)
    except ValueError:
        payload = None
    raw = _error_text(payload)
    detail = _ERROR_DETAILS.get(raw) if raw else None
    if detail is None and raw:
        detail = raw
    if detail is None and response.status == 404:
        detail = "请检查 URL 是否为 /device/music，并确认 MCP 镜像已更新、设备播放已启用"
    if detail is None and raw_body:
        text = raw_body.decode("utf-8", "replace").strip()
        if text and not text.startswith("<"):
            detail = text[:200]
    suffix = f"：{detail}" if detail else ""
    return ValueError(f"网易云音频服务返回 HTTP {response.status}{suffix}")


async def fetch_netease_audio(config, song_name):
    config = config or {}
    enabled = config.get("enabled")
    if enabled in (False, "false", "False", 0, "0"):
        raise ValueError("网易云设备播放已关闭")
    url = str(config.get("url") or "").strip()
    if not url:
        raise ValueError("网易云设备播放未配置接口地址")
    token = str(config.get("token") or "").strip()
    if not token:
        raise ValueError("网易云设备播放未配置共享令牌")
    timeout = aiohttp.ClientTimeout(total=50, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            url,
            headers={"Authorization": f"Bearer {token}"},
            json={"keyword": song_name},
            allow_redirects=False,
        ) as response:
            if response.status != 200:
                raise await _http_error(response)
            if response.content_type not in ("audio/wav", "audio/x-wav"):
                raise ValueError("网易云音频服务未返回 WAV 音频")
            audio_file = tempfile.NamedTemporaryFile(prefix="xiaozhi-netease-", suffix=".wav")
            try:
                size = 0
                async for chunk in response.content.iter_chunked(64 * 1024):
                    size += len(chunk)
                    if size > MAX_AUDIO_BYTES:
                        raise ValueError("网易云音频超过大小限制")
                    audio_file.write(chunk)
                audio_file.seek(0)
                header = audio_file.read(12)
                if size <= 44 or header[:4] != b"RIFF" or header[8:] != b"WAVE":
                    raise ValueError("网易云音频内容无效")
                return audio_file
            except BaseException:
                audio_file.close()
                raise
