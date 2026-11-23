"""按智能体选定的一家构造会话。不会同时创建三家。"""

from core.providers.e2e.doubao import DoubaoSession
from core.providers.e2e.qwen import QwenSession
from core.providers.e2e.tencent import TencentSession
from core.providers.e2e.tools import (
    credentials_ready,
    model_or_voice,
    normalize_provider,
    provider_config,
    split_tools,
)


def create_session(config, provider, voice, instructions, functions, on_event):
    provider = normalize_provider(provider)
    if not provider or not credentials_ready(config, provider):
        return None
    flat_tools, nested_tools = split_tools(functions)
    block = provider_config(config, provider)
    chosen = model_or_voice(config, provider, voice)
    if provider == "tencent":
        return TencentSession(block, chosen, instructions, flat_tools, on_event)
    if provider == "doubao":
        return DoubaoSession(block, chosen, instructions, flat_tools, on_event)
    if provider == "qwen":
        return QwenSession(block, chosen, instructions, nested_tools, on_event)
    return None
