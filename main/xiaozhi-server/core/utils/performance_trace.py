"""Lightweight response-pipeline timestamp logging.

The normal logger timestamp is useful for reading logs, while ``monotonic_ms`` is
the source of truth for calculating durations inside one server process.
"""

import time


def performance_trace_enabled(conn) -> bool:
    """Read the current server setting, including for existing connections."""
    server = getattr(conn, "server", None)
    config = getattr(server, "config", None)
    if config is None:
        config = getattr(conn, "config", None)
    log_config = (config or {}).get("log")
    return (
        isinstance(log_config, dict)
        and log_config.get("enable_performance_trace") is True
    )


def log_perf(conn, event: str, **fields) -> None:
    """Write one machine-readable performance timestamp without changing flow."""
    try:
        if not performance_trace_enabled(conn):
            return
        logger = getattr(conn, "logger", None)
        if logger is None:
            return
        parts = [
            "[PERF]",
            f"event={event}",
            f"server_ms={int(time.time() * 1000)}",
            f"monotonic_ms={int(time.perf_counter() * 1000)}",
        ]
        for key, value in fields.items():
            if value is not None:
                parts.append(f"{key}={value}")
        logger.bind(tag="performance").info(" ".join(parts))
    except Exception:
        return


def log_perf_at(conn, event: str, server_ms: int, monotonic_ms: int, **fields) -> None:
    """Log a timestamp captured earlier, for example the last voiced frame."""
    try:
        if not performance_trace_enabled(conn):
            return
        logger = getattr(conn, "logger", None)
        if logger is None:
            return
        parts = [
            "[PERF]",
            f"event={event}",
            f"server_ms={server_ms}",
            f"monotonic_ms={monotonic_ms}",
        ]
        for key, value in fields.items():
            if value is not None:
                parts.append(f"{key}={value}")
        logger.bind(tag="performance").info(" ".join(parts))
    except Exception:
        return
