"""Prepare a Listen Notes episode for the current device audio queue."""

import asyncio
import ipaddress
import json
import tempfile
from urllib.parse import urljoin

import aiohttp
from aiohttp.resolver import ThreadedResolver
from yarl import URL

from plugins_func.register import Action, ActionResponse
from .play_music import _enqueue_music

MAX_AUDIO_BYTES = 128 * 1024 * 1024
REDIRECT_CODES = {301, 302, 303, 307, 308}
IPV6_MULTICAST_OR_TRANSITION = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("2001::/32"),
    ipaddress.ip_network("2002::/16"),
)


def _public_ip(address):
    ip = ipaddress.ip_address(address)
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None:
            return _public_ip(ip.ipv4_mapped)
        if any(ip in network for network in IPV6_MULTICAST_OR_TRANSITION):
            return False
        if ip.is_site_local:
            return False
    return ip.is_global and not ip.is_multicast and not ip.is_reserved


class PublicAudioResolver(ThreadedResolver):
    async def resolve(self, host, port=0, family=0):
        records = await super().resolve(host, port, family)
        public = [record for record in records if _public_ip(record["host"])]
        if not public:
            raise OSError("播客音频域名未解析到公网地址")
        return public


def _media_url(value):
    if not isinstance(value, str):
        raise ValueError("该单集没有音频地址")
    url = URL(value)
    host = url.raw_host
    if (url.scheme not in ("http", "https") or not host or url.raw_user is not None
            or url.raw_password is not None or url.port != (443 if url.scheme == "https" else 80)
            or "%" in host):
        raise ValueError("播客音频地址无效")
    # aiohttp bypasses the resolver for IP literals.
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        if ":" in host:
            raise ValueError("播客音频地址无效") from None
    else:
        if not _public_ip(literal):
            raise ValueError("播客音频地址必须可从公网访问")
    return url.with_fragment(None)


def _audio_format(header):
    if header.startswith(b"ID3") or (len(header) >= 2 and header[0] == 255 and header[1] & 224 == 224):
        return ".mp3"
    if header[4:8] == b"ftyp":
        return ".m4a"
    if header.startswith(b"OggS"):
        return ".ogg"
    if header.startswith(b"RIFF") and header[8:12] == b"WAVE":
        return ".wav"
    if header.startswith(b"fLaC"):
        return ".flac"
    raise ValueError("播客地址未返回可识别的音频")


async def _save_audio(response):
    if response.status != 200:
        raise ValueError(f"播客音频返回 HTTP {response.status}")
    if response.content_length is not None and response.content_length > MAX_AUDIO_BYTES:
        raise ValueError("播客音频超过 128 MiB")
    header = await response.content.readexactly(12)
    audio_file = tempfile.NamedTemporaryFile(prefix="xiaozhi-podcast-", suffix=_audio_format(header))
    try:
        size = audio_file.write(header)
        async for chunk in response.content.iter_chunked(64 * 1024):
            size += len(chunk)
            if size > MAX_AUDIO_BYTES:
                raise ValueError("播客音频超过 128 MiB")
            audio_file.write(chunk)
        audio_file.flush()
        return audio_file
    except BaseException:
        audio_file.close()
        raise


async def _download_episode(value):
    url = _media_url(value)
    resolver = PublicAudioResolver()
    try:
        connector = aiohttp.TCPConnector(resolver=resolver, use_dns_cache=False)
        timeout = aiohttp.ClientTimeout(connect=5, sock_read=12)
        async with aiohttp.ClientSession(connector=connector, timeout=timeout, trust_env=False,
                                         cookie_jar=aiohttp.DummyCookieJar()) as session:
            for _ in range(6):
                async with session.get(url, allow_redirects=False) as response:
                    if response.status not in REDIRECT_CODES:
                        return await _save_audio(response)
                    location = response.headers.get("Location")
                    if not location:
                        raise ValueError("播客音频重定向缺少地址")
                    url = _media_url(urljoin(str(url), location))
            raise ValueError("播客音频重定向次数过多")
    finally:
        await resolver.close()


async def queue_listennotes_episode(conn, payload, sentence_id):
    def cancelled():
        return conn.client_abort or conn.sentence_id != sentence_id or conn.stop_event.is_set()

    if cancelled():
        return ActionResponse(action=Action.RECORD, result="播放已取消")
    try:
        if isinstance(payload, str):
            payload = json.loads(payload)
        data = payload.get("data") if isinstance(payload, dict) and payload.get("ok") is True else None
        if not isinstance(data, dict):
            raise ValueError("没有找到可播放的播客单集")
        audio_file = await asyncio.wait_for(_download_episode(data.get("audioUrl")), timeout=45)
    except (ValueError, aiohttp.ClientError, OSError, asyncio.TimeoutError, asyncio.IncompleteReadError) as error:
        conn.logger.bind(tag=__name__).warning(f"Listen Notes 播客音频准备失败 ({type(error).__name__})")
        return ActionResponse(action=Action.ERROR, response="暂时无法准备这期播客的音频，请稍后再试")
    if cancelled():
        audio_file.close()
        return ActionResponse(action=Action.RECORD, result="播放已取消")
    title = str(data.get("title") or "播客单集")[:100]
    announcement = f"正在播放《{title}》"
    try:
        _enqueue_music(conn, audio_file.name, announcement, audio_file=audio_file)
    except BaseException:
        audio_file.close()
        raise
    return ActionResponse(action=Action.RECORD, result="播客已进入设备播放队列", response=announcement)
