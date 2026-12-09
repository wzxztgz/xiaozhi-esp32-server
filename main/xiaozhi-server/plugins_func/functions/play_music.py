import os
import re
import time
import random
import shutil
import difflib
import traceback
from pathlib import Path
from core.providers.tts.dto.dto import TTSMessageDTO, SentenceType, ContentType
from plugins_func.register import register_function, ToolType, ActionResponse, Action
from .netease_audio import fetch_netease_audio
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.connection import ConnectionHandler

TAG = __name__

MUSIC_CACHE = {}

play_music_function_desc = {
    "type": "function",
    "function": {
        "name": "play_music",
        "description": "当用户要求播放音乐、歌曲时调用。",
        "parameters": {
            "type": "object",
            "properties": {
                "song_name": {
                    "type": "string",
                    "description": (
                        "歌曲名称。用户明确指定歌名时返回歌名；"
                        "仅当用户明确要求随便播/随机播放时才为'random'。"
                        "示例: ```用户:播放两只老虎\n参数：两只老虎``` "
                        "```用户:随便播一首\n参数：random``` "
                        "```用户:随机播放音乐\n参数：random```"
                    ),
                }
            },
            "required": ["song_name"],
        },
    },
}


def _netease_audio_config(conn: "ConnectionHandler"):
    config = conn.config.get("server", {}).get("netease_audio") or {}
    return config if isinstance(config, dict) else {}


def _netease_audio_enabled(conn: "ConnectionHandler") -> bool:
    config = _netease_audio_config(conn)
    enabled = config.get("enabled")
    if enabled in (False, "false", "False", 0, "0"):
        return False
    return bool(config.get("url"))


def append_music_to_prompt(conn: "ConnectionHandler"):
    """function_call 模式下把本地曲库写入系统提示，避免瞎荐不可播的歌。"""
    if getattr(conn, "intent_type", None) != "function_call":
        return
    intent_name = conn.config.get("selected_module", {}).get("Intent")
    funcs = (
        conn.config.get("Intent", {}).get(intent_name, {}).get("functions", [])
        if intent_name
        else []
    )
    if "play_music" not in funcs:
        return

    initialize_music_handler(conn)
    _refresh_music_files()
    names = MUSIC_CACHE.get("music_file_names") or []
    if _netease_audio_enabled(conn):
        tip = (
            "\n你可以通过 play_music 播放歌曲：优先匹配本地曲库，本地没有时会在线检索。"
            "向用户推荐歌曲时优先从本地曲库选择；用户点播列表外的真实歌曲时也可直接调用 play_music。\n"
        )
    else:
        tip = (
            "\n当前只能播放本地曲库中的歌曲。向用户推荐或确认点播时，必须从下列歌名中选择；"
            "若用户点播不在列表中的歌，请如实说明本地没有这首，不要编造能播放。\n"
        )
    tip += f"<musicNames>{names}</musicNames>\n"
    conn.prompt += tip
    if getattr(conn, "dialogue", None) is not None:
        conn.dialogue.update_system_message(conn.prompt)


@register_function("play_music", play_music_function_desc, ToolType.SYSTEM_CTL)
async def play_music(conn: "ConnectionHandler", song_name: str):
    try:
        # 指定歌名时优先扫本地 music 目录，命中则不调网易云
        if song_name != "random":
            played = await handle_music_command(
                conn, f"播放音乐 {song_name}", allow_random=False
            )
            if played:
                return ActionResponse(
                    action=Action.RECORD,
                    result="指令已接收",
                    response="正在为您播放音乐",
                )

            config = _netease_audio_config(conn)
            if _netease_audio_enabled(conn):
                conn.logger.bind(tag=TAG).info(
                    f"本地未命中，尝试网易云在线拉取: {song_name}"
                )
                sentence_id = conn.sentence_id
                audio_file = await fetch_netease_audio(config, song_name)
                if (
                    conn.client_abort
                    or conn.sentence_id != sentence_id
                    or conn.stop_event.is_set()
                ):
                    audio_file.close()
                    return ActionResponse(action=Action.RECORD, result="播放已取消")
                text = f"正在播放《{song_name}》"
                cached_rel = _cache_netease_to_music_dir(conn, song_name, audio_file)
                if cached_rel:
                    audio_file.close()
                    music_path = os.path.join(MUSIC_CACHE["music_dir"], cached_rel)
                    _enqueue_music(conn, music_path, text)
                else:
                    _enqueue_music(
                        conn, audio_file.name, text, audio_file=audio_file
                    )
                return ActionResponse(
                    action=Action.RECORD,
                    result="音乐已进入设备播放队列",
                    response=text,
                )

            conn.logger.bind(tag=TAG).warning(
                f"本地未找到歌曲且网易云未配置可用 url，无法在线拉取: {song_name}"
            )
            return ActionResponse(
                action=Action.RESPONSE,
                result="song_not_found",
                response=f"本地曲库没有歌曲《{song_name}》",
            )

        played = await handle_music_command(
            conn, "随机播放音乐", allow_random=True
        )
        if not played:
            return ActionResponse(
                action=Action.RESPONSE,
                result="song_not_found",
                response="本地音乐库里暂时没有可播放的歌曲",
            )
        return ActionResponse(
            action=Action.RECORD, result="指令已接收", response="正在为您播放音乐"
        )
    except Exception as e:
        conn.logger.bind(tag=TAG).error(f"处理音乐意图错误: {e}")
        if song_name != "random":
            return ActionResponse(
                action=Action.RESPONSE,
                result=str(e),
                response=f"没有找到歌曲《{song_name}》",
            )
        return ActionResponse(
            action=Action.RESPONSE, result=str(e), response="播放音乐时出错了"
        )


def _extract_song_name(text):
    """从用户输入中提取歌名"""
    for keyword in ["播放音乐"]:
        if keyword in text:
            parts = text.split(keyword)
            if len(parts) > 1:
                return parts[1].strip()
    return None


def _find_best_match(potential_song, music_files):
    """查找最匹配的歌曲。

    同时比对完整相对路径名、文件名，以及按 -/_/— 拆开的片段，
    便于「给陌生的你听」命中「张思源-给陌生的你听」。
    """
    if not potential_song:
        return None

    needle = potential_song.strip()
    best_match = None
    highest_ratio = 0

    for music_file in music_files:
        stem = os.path.splitext(music_file)[0]
        base = os.path.basename(stem)
        candidates = {stem, base}
        for part in re.split(r"[-_—－/]", base):
            part = part.strip()
            if part:
                candidates.add(part)

        for candidate in candidates:
            if needle == candidate:
                ratio = 1.0
            elif needle in candidate or candidate in needle:
                ratio = 0.92
            else:
                ratio = difflib.SequenceMatcher(None, needle, candidate).ratio()
            if ratio > highest_ratio and ratio > 0.4:
                highest_ratio = ratio
                best_match = music_file
    return best_match


def get_music_files(music_dir, music_ext):
    music_dir = Path(music_dir)
    music_files = []
    music_file_names = []
    for file in music_dir.rglob("*"):
        # 判断是否是文件
        if file.is_file():
            # 获取文件扩展名
            ext = file.suffix.lower()
            # 判断扩展名是否在列表中
            if ext in music_ext:
                # 添加相对路径
                music_files.append(str(file.relative_to(music_dir)))
                music_file_names.append(
                    os.path.splitext(str(file.relative_to(music_dir)))[0]
                )
    return music_files, music_file_names


def initialize_music_handler(conn: "ConnectionHandler"):
    global MUSIC_CACHE
    if MUSIC_CACHE == {}:
        plugins_config = conn.config.get("plugins", {})
        if "play_music" in plugins_config:
            MUSIC_CACHE["music_config"] = plugins_config["play_music"]
            MUSIC_CACHE["music_dir"] = os.path.abspath(
                MUSIC_CACHE["music_config"].get("music_dir", "./music")  # 默认路径修改
            )
            MUSIC_CACHE["music_ext"] = MUSIC_CACHE["music_config"].get(
                "music_ext", (".mp3", ".wav", ".p3")
            )
            MUSIC_CACHE["refresh_time"] = MUSIC_CACHE["music_config"].get(
                "refresh_time", 60
            )
        else:
            MUSIC_CACHE["music_dir"] = os.path.abspath("./music")
            MUSIC_CACHE["music_ext"] = (".mp3", ".wav", ".p3")
            MUSIC_CACHE["refresh_time"] = 60
        # 获取音乐文件列表
        _refresh_music_files(force=True)
    return MUSIC_CACHE


def _refresh_music_files(force=False):
    """刷新本地曲库索引。"""
    global MUSIC_CACHE
    if "music_dir" not in MUSIC_CACHE:
        return
    if not force and "scan_time" in MUSIC_CACHE:
        if time.time() - MUSIC_CACHE["scan_time"] <= MUSIC_CACHE["refresh_time"]:
            return
    if not os.path.exists(MUSIC_CACHE["music_dir"]):
        MUSIC_CACHE["music_files"] = []
        MUSIC_CACHE["music_file_names"] = []
        MUSIC_CACHE["scan_time"] = time.time()
        return
    MUSIC_CACHE["music_files"], MUSIC_CACHE["music_file_names"] = get_music_files(
        MUSIC_CACHE["music_dir"], MUSIC_CACHE["music_ext"]
    )
    MUSIC_CACHE["scan_time"] = time.time()


def _sanitize_music_filename(song_name: str) -> str:
    """把歌名整理成可写入 music 目录的文件名（不含扩展名）。"""
    name = (song_name or "").strip()
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name)
    name = re.sub(r"\s+", " ", name).strip(" .")
    if not name:
        name = "netease_track"
    return name[:80]


def _cache_netease_to_music_dir(conn: "ConnectionHandler", song_name: str, audio_file):
    """将网易云拉取成功的 WAV 缓存到 music 目录，返回相对路径；失败返回 None。"""
    try:
        initialize_music_handler(conn)
        music_dir = MUSIC_CACHE["music_dir"]
        os.makedirs(music_dir, exist_ok=True)
        filename = f"{_sanitize_music_filename(song_name)}.wav"
        dest_path = os.path.join(music_dir, filename)
        audio_file.seek(0)
        with open(dest_path, "wb") as dest:
            shutil.copyfileobj(audio_file, dest)
        _refresh_music_files(force=True)
        conn.logger.bind(tag=TAG).info(f"网易云音频已缓存到本地: {dest_path}")
        return filename
    except Exception as e:
        conn.logger.bind(tag=TAG).warning(f"缓存网易云音频到本地失败: {e}")
        return None


async def handle_music_command(conn: "ConnectionHandler", text, allow_random=False):
    """处理音乐播放指令。

    allow_random=True 时，未指定歌名才从本地曲库随机播放；
    指定了歌名却匹配不到时，不再静默随机，返回 False 由上层如实回复。
    """
    initialize_music_handler(conn)
    global MUSIC_CACHE

    clean_text = re.sub(r"[^\w\s]", "", text).strip()
    conn.logger.bind(tag=TAG).debug(f"检查是否是音乐命令: {clean_text}")

    if not os.path.exists(MUSIC_CACHE["music_dir"]):
        conn.logger.bind(tag=TAG).error(f"音乐目录不存在: {MUSIC_CACHE['music_dir']}")
        return False

    _refresh_music_files()

    potential_song = _extract_song_name(clean_text)
    if potential_song:
        best_match = _find_best_match(potential_song, MUSIC_CACHE["music_files"])
        if best_match:
            conn.logger.bind(tag=TAG).info(f"找到最匹配的歌曲: {best_match}")
            return await play_local_music(conn, specific_file=best_match)
        conn.logger.bind(tag=TAG).info(f"未找到匹配歌曲: {potential_song}")
        return False

    if allow_random:
        return await play_local_music(conn)

    return False


def _get_random_play_prompt(song_name):
    """生成随机播放引导语"""
    # 移除文件扩展名
    clean_name = os.path.splitext(song_name)[0]
    prompts = [
        f"正在为您播放，《{clean_name}》",
        f"请欣赏歌曲，《{clean_name}》",
        f"即将为您播放，《{clean_name}》",
        f"现在为您带来，《{clean_name}》",
        f"让我们一起聆听，《{clean_name}》",
        f"接下来请欣赏，《{clean_name}》",
        f"此刻为您献上，《{clean_name}》",
    ]
    # 直接使用random.choice，不设置seed
    return random.choice(prompts)


async def play_local_music(conn: "ConnectionHandler", specific_file=None):
    global MUSIC_CACHE
    """播放本地音乐文件，成功返回 True，失败返回 False。"""
    try:
        if not os.path.exists(MUSIC_CACHE["music_dir"]):
            conn.logger.bind(tag=TAG).error(
                f"音乐目录不存在: " + MUSIC_CACHE["music_dir"]
            )
            return False

        # 确保路径正确性
        if specific_file:
            selected_music = specific_file
            music_path = os.path.join(MUSIC_CACHE["music_dir"], specific_file)
        else:
            if not MUSIC_CACHE["music_files"]:
                conn.logger.bind(tag=TAG).error("未找到MP3音乐文件")
                return False
            selected_music = random.choice(MUSIC_CACHE["music_files"])
            music_path = os.path.join(MUSIC_CACHE["music_dir"], selected_music)

        if not os.path.exists(music_path):
            conn.logger.bind(tag=TAG).error(f"选定的音乐文件不存在: {music_path}")
            return False
        text = _get_random_play_prompt(selected_music)
        _enqueue_music(conn, music_path, text)
        return True

    except Exception as e:
        conn.logger.bind(tag=TAG).error(f"播放音乐失败: {str(e)}")
        conn.logger.bind(tag=TAG).error(f"详细错误: {traceback.format_exc()}")
        return False


def _enqueue_music(conn, music_path, text, audio_file=None):
    conn.tts.store_tts_text(conn.sentence_id, text)
    queue = conn.tts.tts_text_queue
    if conn.intent_type == "intent_llm":
        queue.put(TTSMessageDTO(conn.sentence_id, SentenceType.FIRST, ContentType.ACTION))
    queue.put(TTSMessageDTO(conn.sentence_id, SentenceType.MIDDLE, ContentType.TEXT, content_detail=text))
    message = TTSMessageDTO(conn.sentence_id, SentenceType.MIDDLE, ContentType.FILE, content_file=music_path)
    # Retain the temporary file until the TTS worker decodes or discards this message.
    message.temporary_audio_file = audio_file
    queue.put(message)
    if conn.intent_type == "intent_llm":
        queue.put(TTSMessageDTO(conn.sentence_id, SentenceType.LAST, ContentType.ACTION))
