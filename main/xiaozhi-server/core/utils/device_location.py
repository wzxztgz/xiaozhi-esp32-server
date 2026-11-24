"""设备所在城市。

优先级：已经解析好的结果、基站城市、IP 缓存、配置的默认城市。
这里不发起网络请求。IP 查询仍由提示词初始化和天气工具完成。
"""

DEFAULT_CITY = "上海"

_UNUSABLE = {
    "",
    "未知",
    "未知位置",
    "none",
    "null",
    "undefined",
    "nil",
}

# 端到端提示里没有城市时，模型常把这些词当成 location 传给天气工具。
_UNSPECIFIED = _UNUSABLE | {
    "这里",
    "这儿",
    "本地",
    "当地",
    "当前位置",
    "我的位置",
    "我这里",
    "默认",
    "默认位置",
    "默认城市",
    "default",
    "current",
    "local",
    "here",
}


def usable_city(value) -> str:
    city = str(value or "").strip()
    if not city or city.lower() in _UNUSABLE:
        return ""
    return city


def is_unspecified_location(value) -> bool:
    text = str(value or "").strip()
    return not text or text.lower() in _UNSPECIFIED


def configured_default_location(config) -> str:
    plugins = config.get("plugins") if isinstance(config, dict) else None
    weather = plugins.get("get_weather") if isinstance(plugins, dict) else None
    if isinstance(weather, dict):
        city = usable_city(weather.get("default_location"))
        if city:
            return city
    return DEFAULT_CITY


def city_from_cell(cell_location) -> str:
    if not isinstance(cell_location, dict):
        return ""
    return usable_city(cell_location.get("city"))


def resolve_device_city(conn) -> tuple:
    """返回 (城市, 来源)。来源是 resolved / cell / ip / default。"""
    if getattr(conn, "location_ready", False):
        manager = getattr(conn, "prompt_manager", None)
        city = usable_city(getattr(manager, "weather_location", ""))
        if city:
            return city, "resolved"

    city = city_from_cell(getattr(conn, "cell_location", None))
    if city:
        return city, "cell"

    client_ip = getattr(conn, "client_ip", None)
    if client_ip:
        try:
            from core.utils.cache.manager import cache_manager, CacheType

            cached_ip = cache_manager.get(CacheType.IP_INFO, client_ip)
            if isinstance(cached_ip, dict):
                city = usable_city(cached_ip.get("city"))
                if city:
                    return city, "ip"
            cached_location = usable_city(cache_manager.get(CacheType.LOCATION, client_ip))
            if cached_location and "附近" not in cached_location and "粗略" not in cached_location:
                return cached_location, "ip"
        except Exception:
            pass

    config = getattr(conn, "config", None)
    return configured_default_location(config if isinstance(config, dict) else {}), "default"
