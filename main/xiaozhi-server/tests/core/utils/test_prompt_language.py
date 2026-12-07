"""德语音色把系统提示词锁成只说德语。"""
from pathlib import Path
from unittest.mock import MagicMock

from core.utils.cache.config import CacheType
from core.utils.prompt_manager import PromptManager


def _prompt_manager(tts_config):
    pm = PromptManager.__new__(PromptManager)
    pm.cache_manager = MagicMock()
    pm.CacheType = CacheType
    pm.logger = MagicMock()
    pm.cell_location_text = ""
    pm.weather_location = ""
    pm.context_data = ""
    pm.config = {
        "selected_module": {"TTS": "TTS_HSDSTTS_V2"},
        "TTS": {"TTS_HSDSTTS_V2": tts_config},
    }
    template_path = Path(__file__).resolve().parents[3] / "agent-base-prompt.txt"
    pm.base_prompt_template = template_path.read_text(encoding="utf-8")
    pm._get_current_time_info = lambda: ("今天", "星期三", "")
    pm.cache_manager.get.return_value = ""
    return pm


def test_german_voice_locks_reply_language_even_if_config_language_is_chinese():
    prompt = _prompt_manager(
        {
            "language": "普通话",
            "private_voice": "de_female_bv081_uranus_bigtts",
        }
    ).build_enhanced_prompt("你会中文和英文", "dev-1")

    assert "The configured voice speaks ONLY 德语" in prompt
    assert "Only switch languages if the user explicitly asks" not in prompt
    assert "Do not insert Chinese or English fillers" in prompt
    assert "Use grounded, natural spoken words like" not in prompt
    assert "要继续听吗" not in prompt


def test_chinese_voice_can_still_switch_when_asked():
    prompt = _prompt_manager(
        {
            "language": "普通话",
            "private_voice": "zh_female_xiaohe_uranus_bigtts",
        }
    ).build_enhanced_prompt("你是小智", "dev-1")

    assert "Only switch languages if the user explicitly asks" in prompt
    assert "The configured voice speaks ONLY" not in prompt
    assert "我在呢" in prompt
