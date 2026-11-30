"""Tests for the recursive config merge in config/config_loader.py."""
from config.config_loader import apply_local_server_overrides, merge_configs


def test_merge_simple_override():
    default = {"a": 1, "b": 2}
    custom = {"b": 99}
    assert merge_configs(default, custom) == {"a": 1, "b": 99}


def test_merge_adds_new_key():
    default = {"a": 1}
    custom = {"b": 2}
    assert merge_configs(default, custom) == {"a": 1, "b": 2}


def test_merge_recursive_dict():
    default = {"x": {"a": 1, "b": 2}}
    custom = {"x": {"b": 99}}
    assert merge_configs(default, custom) == {"x": {"a": 1, "b": 99}}


def test_merge_deep_recursive():
    default = {"a": {"b": {"c": 1, "d": 2}}}
    custom = {"a": {"b": {"c": 99}}}
    assert merge_configs(default, custom) == {"a": {"b": {"c": 99, "d": 2}}}


def test_merge_replaces_non_dict_with_dict():
    default = {"a": 1}
    custom = {"a": {"nested": True}}
    assert merge_configs(default, custom) == {"a": {"nested": True}}


def test_merge_replaces_dict_with_non_dict():
    default = {"a": {"nested": True}}
    custom = {"a": 1}
    assert merge_configs(default, custom) == {"a": 1}


def test_local_server_keeps_voice_activation_switch():
    api = {
        "server": {
            "ip": "0.0.0.0",
            "auth": {"enabled": True, "extra": "drop"},
            "voice_activation": {"confirm_enabled": False},
            "cell_location": {"enabled": True},
        }
    }
    local = {"server": {"ip": "127.0.0.1", "port": 8000, "auth_key": "local-key"}}

    apply_local_server_overrides(api, local)

    server = api["server"]
    assert server["ip"] == "127.0.0.1"
    assert server["port"] == 8000
    assert server["auth_key"] == "local-key"
    assert server["auth"] == {"enabled": True}
    assert server["voice_activation"] == {"confirm_enabled": False}
    assert server["cell_location"] == {"enabled": True}


def test_merge_does_not_mutate_defaults():
    default = {"a": {"b": 1}}
    custom = {"a": {"c": 2}}
    merge_configs(default, custom)
    assert default == {"a": {"b": 1}}  # unchanged