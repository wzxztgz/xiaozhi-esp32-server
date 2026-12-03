import tempfile

import aiohttp

MAX_AUDIO_BYTES = 24_000 * 2 * 600 + 44


async def fetch_netease_audio(config, song_name):
    token = config.get("token", "")
    if not token:
        raise ValueError("网易云设备播放未配置共享令牌")
    timeout = aiohttp.ClientTimeout(total=50, connect=5)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post(
            config["url"],
            headers={"Authorization": f"Bearer {token}"},
            json={"keyword": song_name},
            allow_redirects=False,
        ) as response:
            if response.status != 200:
                raise ValueError(f"网易云音频服务返回 HTTP {response.status}")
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
