"""把角色音色和语言配置收成对话语种。德语音色只说德语。"""

GERMAN_LANGUAGE_NAMES = frozenset({"德语", "德文", "german", "de", "de-de"})


def normalize_language_name(language) -> str:
    text = str(language or "").strip()
    return text.lower() if text.isascii() else text


def is_german_language(language) -> bool:
    return normalize_language_name(language) in GERMAN_LANGUAGE_NAMES


def is_german_voice(voice) -> bool:
    return str(voice or "").startswith("de_")


def selected_tts_voice(tts_config: dict | None) -> str:
    config = tts_config or {}
    return str(config.get("private_voice") or config.get("speaker") or "")


def locks_german(language, voice) -> bool:
    """德语音色或德语配置一旦生效，对话和合成都不再使用其他语种。"""
    return is_german_voice(voice) or is_german_language(language)


def german_explicit_language(resource_id, language, voice) -> str | None:
    if resource_id != "seed-tts-2.0":
        return None
    if locks_german(language, voice):
        return "de"
    return None
