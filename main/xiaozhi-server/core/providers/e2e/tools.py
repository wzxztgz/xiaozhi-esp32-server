"""工具描述转换，以及是否进入探索模式的判断。"""

import json
import re

from plugins_func.register import Action

PROVIDERS = ("tencent", "doubao", "qwen")
VOICES = ("female", "male")

_DEFAULT_MODELS = {
    "tencent": {
        "female": "audio-s-realtime-3.0",
        "male": "audio-gg-3.8-live",
    },
    "doubao": {
        "female": "zh_female_vv_jupiter_bigtts",
        "male": "zh_male_yunzhou_jupiter_bigtts",
    },
    "qwen": {
        "female": "Tina",
        "male": "Ethan",
    },
}


def normalize_provider(value) -> str:
    if not isinstance(value, str):
        return ""
    provider = value.strip().lower()
    return provider if provider in PROVIDERS else ""


def normalize_voice(value) -> str:
    if not isinstance(value, str):
        return ""
    voice = value.strip().lower()
    return voice if voice in VOICES else ""


def should_enter(ete_voice, provider) -> bool:
    """设备和智能体两边都明确选择时才进入探索模式。"""
    return bool(normalize_voice(ete_voice) and normalize_provider(provider))


def provider_config(config: dict, provider: str) -> dict:
    block = (config or {}).get(f"{provider}_ete") or {}
    return block if isinstance(block, dict) else {}


def credentials_ready(config: dict, provider: str) -> bool:
    block = provider_config(config, provider)
    if provider == "tencent":
        return all(str(block.get(key) or "").strip() for key in ("appid", "secret_id", "secret_key"))
    return bool(str(block.get("api_key") or "").strip())


def model_or_voice(config: dict, provider: str, voice: str) -> str:
    block = provider_config(config, provider)
    if provider == "tencent":
        models = block.get("models") or {}
        chosen = models.get(voice) if isinstance(models, dict) else None
        if not (isinstance(chosen, str) and chosen.strip()):
            chosen = block.get(f"{voice}_model")
    else:
        voices = block.get("voices") or {}
        chosen = voices.get(voice) if isinstance(voices, dict) else None
        if not (isinstance(chosen, str) and chosen.strip()):
            chosen = block.get(f"{voice}_voice")
    if isinstance(chosen, str) and chosen.strip():
        return chosen.strip()
    return _DEFAULT_MODELS[provider][voice]


def merge_provider_block(current, incoming) -> dict:
    """控制台里填了的字段覆盖本地配置。空密钥不覆盖，config.yaml 继续兜底。"""
    base = current if isinstance(current, dict) else {}
    if not isinstance(incoming, dict):
        return dict(base)
    merged = dict(base)
    for key, value in incoming.items():
        if value is None or value == "":
            continue
        if isinstance(value, dict):
            nested_base = base.get(key) if isinstance(base.get(key), dict) else {}
            nested = dict(nested_base)
            for child_key, child_value in value.items():
                if child_value is None or child_value == "":
                    continue
                nested[child_key] = child_value
            merged[key] = nested
        else:
            merged[key] = value
    return merged


_WEB_SEARCH_RESTRAINT = (
    "能直接回答的问题不要调用这个工具。"
    "只有最新新闻、刚发生的事、你确实不知道的实时信息才搜索。"
)


_WEATHER_LOCAL = "用户没指定城市时也要调用本工具，location 留空，服务端会用设备定位或默认城市。"


def _prepare_tool_description(name: str, description: str) -> str:
    description = _restrain_web_search(name, description or "")
    if name != "get_weather":
        return description
    kept = []
    for part in re.split(r"(?<=[。！])", description):
        if "不要调用" in part:
            continue
        kept.append(part)
    text = "".join(kept).strip()
    if "留空" not in text:
        text = (text.rstrip("。") + "。" if text else "") + _WEATHER_LOCAL
    return text


def split_tools(functions) -> tuple:
    """返回 (扁平工具, OpenAI 嵌套工具)。不包含 direct_answer。"""
    flat = []
    nested = []
    for item in functions or []:
        if not isinstance(item, dict):
            continue
        function = item.get("function") if isinstance(item.get("function"), dict) else item
        name = function.get("name")
        if not name or name == "direct_answer":
            continue
        parameters = function.get("parameters") or {"type": "object", "properties": {}}
        description = _prepare_tool_description(name, function.get("description") or "")
        flat.append(
            {
                "type": "function",
                "name": name,
                "description": description,
                "parameters": parameters,
            }
        )
        nested.append(
            {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": parameters,
                },
            }
        )
    return flat, nested


def spoken_tool_text(text: str) -> str:
    """把工具交给模型的提示收成可以朗读的句子。

    audio-s 会把 response.instructions 原样念出来。新闻提示里的说明不能念给用户。
    """
    raw = " ".join((text or "").split())
    if not raw:
        return "没有查到结果"
    kept = []
    for line in (text or "").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("根据下列数据"):
            continue
        if stripped[:1] in "(（":
            continue
        kept.append(stripped)
    body = " ".join(kept).strip() or raw
    title = re.search(r"新闻标题[:：]\s*(.+?)(?:\s+详细内容[:：]|$)", body)
    if title:
        headline = title.group(1).strip()
        detail = ""
        if "详细内容" in body:
            detail = re.split(r"详细内容[:：]", body, maxsplit=1)[-1].strip()
            if len(detail) > 220:
                detail = detail[:220].rstrip("，,；; ") + "。"
        if detail:
            return f"{headline}。{detail}"
        return f"{headline}。想听详细内容可以跟我说。"
    if len(body) > 400:
        body = body[:400].rstrip("，,；; ") + "。"
    return body


def tool_output_text(result) -> str:
    if result is None:
        return "工具没有返回结果"
    action = getattr(result, "action", None)
    result_text = _as_text(getattr(result, "result", None))
    response_text = _as_text(getattr(result, "response", None))
    if action == Action.REQLLM:
        return result_text or response_text or "没有查到结果"
    if action == Action.RESPONSE:
        return response_text or result_text or ""
    if action == Action.RECORD:
        return response_text or result_text or "已处理"
    if action in (Action.ERROR, Action.NOTFOUND):
        return response_text or result_text or "工具执行失败"
    return response_text or result_text or ""


_REWRITE_TOOLS = {"web_search", "universal_content_search"}


def needs_spoken_rewrite(name: str, text: str, result=None, mcp: bool = False) -> bool:
    """搜索和 MCP 的资料要先整理成口语。短句和直接给用户的回复保持原样。"""
    action = getattr(result, "action", None)
    if action is not None and action != Action.REQLLM:
        return False
    body = (text or "").strip()
    if not body:
        return False
    structured = _looks_structured(body)
    if mcp or name in _REWRITE_TOOLS or str(name or "").startswith("mcp_"):
        return structured or len(body) > 40
    return structured


def _looks_structured(body: str) -> bool:
    if body[:1] in "{[":
        return True
    if "【" in body or body.count("\n") >= 2:
        return True
    return len(body) > 180


def silence_pcm(duration_ms: int, sample_rate: int = 16000) -> bytes:
    samples = max(0, int(sample_rate * duration_ms / 1000))
    return b"\x00\x00" * samples


def _restrain_web_search(name: str, description: str) -> str:
    """端到端没有 direct_answer，搜索描述上再补一句：能答就别搜。"""
    if name != "web_search":
        return description
    if "不要调用" in description:
        return description
    if description:
        return description.rstrip("。") + "。" + _WEB_SEARCH_RESTRAINT
    return _WEB_SEARCH_RESTRAINT


def _as_text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, ensure_ascii=False)
    except TypeError:
        return str(value)
