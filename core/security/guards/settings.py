import os

from guard import SecurityConfig
from guard import IPInfoManager


def _int_env(name: str, default: int) -> int:
    """Entero del entorno, con su valor por defecto si no es válido."""
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError:
        return default


config = SecurityConfig(
    geo_ip_handler=IPInfoManager("a531a4633623a4"),
    enable_redis=False,
    # El límite global se ajusta por entorno: la suite E2E dispara muchas
    # peticiones desde la misma IP y no debe chocar con el límite de uso.
    rate_limit=_int_env("GUARD_RATE_LIMIT", 200),
    rate_limit_window=_int_env("GUARD_RATE_LIMIT_WINDOW", 60),
)
