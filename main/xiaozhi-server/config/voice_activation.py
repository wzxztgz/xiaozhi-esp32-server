import logging
from functools import lru_cache
from pathlib import Path
from string import Template

import yaml


_DEFAULT_PATH = Path(__file__).with_suffix(".yaml")
_OVERRIDE_PATH = _DEFAULT_PATH.parent.parent / "data" / _DEFAULT_PATH.name
_LOGGER = logging.getLogger(__name__)

# 旧版自定义文件以 speech / prompts 为顶层，部分话术原来归在其他阶段。
_LEGACY_STAGES = {
    "sms.finish": "phone",
    "supplement.finish": "persona",
    "completion": "skills",
    "auth.choose.explicit_refusal": "skills",
    "auth.choose.refusal_context": "skills",
}


@lru_cache(maxsize=1)
def _load_texts():
    defaults = yaml.safe_load(_DEFAULT_PATH.read_text(encoding="utf-8"))
    try:
        overrides = yaml.safe_load(_OVERRIDE_PATH.read_text(encoding="utf-8"))
    except FileNotFoundError:
        overrides = {}
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        _LOGGER.warning("无法读取语音引导话术覆盖文件 %s: %s", _OVERRIDE_PATH, exc)
        overrides = {}
    if overrides is None:
        overrides = {}
    if not isinstance(overrides, dict):
        _LOGGER.warning("语音引导话术覆盖文件应为 YAML 映射: %s", _OVERRIDE_PATH)
        overrides = {}
    return defaults, overrides


def _find_text(config, path):
    for segment in path:
        if not isinstance(config, dict) or segment not in config:
            return None
        config = config[segment]
    return config


def _render(section, key, values):
    defaults, overrides = _load_texts()
    *steps, name = key.split(".")
    path = (*steps, section, name)
    override = _find_text(overrides, path)
    if override is None:
        legacy_stage = _LEGACY_STAGES.get(
            key, _LEGACY_STAGES.get(".".join(steps), steps[0])
        )
        override = _find_text(overrides, (section, f"{legacy_stage}.{name}"))
    if override is not None:
        if isinstance(override, str) and override.strip():
            try:
                return Template(override).substitute(values)
            except (KeyError, ValueError):
                pass
        _LOGGER.warning("语音引导配置项 %s 无效，使用默认内容", ".".join(path))
    return Template(_find_text(defaults, path)).substitute(values)


def speech(key, **values):
    return _render("speech", key, values)


def prompt(key, **values):
    return _render("prompts", key, values)


def flow_settings():
    defaults, overrides = _load_texts()
    flow = overrides.get("flow", {})
    if not isinstance(flow, dict):
        raise ValueError("voice_activation.yaml: flow 必须是映射")
    return {**defaults["flow"], **flow}
