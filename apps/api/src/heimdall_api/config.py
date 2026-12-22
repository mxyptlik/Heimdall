"""Settings from the environment. Anything missing or malformed stops start-up."""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from .money import usd_to_nanos
from .pool import DEFAULT_POOL, Pool, PoolError, load_pool


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    api_key: str = field(repr=False)
    provider_key: str = field(repr=False)
    workspace_id: str
    cap_nanos: int
    pool: Pool
    allow_data_collection: bool
    provider_url: str
    provider_timeout_s: float
    provider_idle_s: float
    host: str
    port: int


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    def need(name: str) -> str:
        value = env.get(name, "").strip()
        if not value:
            raise ConfigError(f"{name} is required")
        return value

    api_key = need("HEIMDALL_API_KEY")
    if len(api_key) < 24:
        raise ConfigError("HEIMDALL_API_KEY must be at least 24 characters")
    try:
        cap = usd_to_nanos(need("HEIMDALL_CAP_USD"))
        timeout = float(env.get("HEIMDALL_PROVIDER_TIMEOUT_S", "1800"))
        idle = float(env.get("HEIMDALL_PROVIDER_IDLE_S", "300"))
        port = int(env.get("HEIMDALL_PORT", "8080"))
    except ValueError as exc:
        raise ConfigError("cap, timeout and port must be valid numbers") from exc
    if not 0 < timeout <= 7200 or not 0 < idle <= 7200:
        raise ConfigError("provider timeouts must be between 0 and 7200 seconds")
    collection = env.get("HEIMDALL_DATA_COLLECTION", "deny")
    if collection not in ("allow", "deny"):
        raise ConfigError("HEIMDALL_DATA_COLLECTION must be 'allow' or 'deny'")
    try:
        pool = load_pool(Path(env.get("HEIMDALL_POOL_FILE") or DEFAULT_POOL))
    except PoolError as exc:
        raise ConfigError(str(exc)) from exc
    return Settings(
        database_url=need("HEIMDALL_DATABASE_URL"),
        api_key=api_key,
        provider_key=need("OPENROUTER_API_KEY"),
        workspace_id=need("HEIMDALL_WORKSPACE_ID"),
        cap_nanos=cap,
        pool=pool,
        allow_data_collection=collection == "allow",
        provider_url=env.get("HEIMDALL_PROVIDER_URL", "https://openrouter.ai/api/v1").rstrip("/"),
        provider_timeout_s=timeout,
        provider_idle_s=idle,
        host=env.get("HEIMDALL_HOST", "127.0.0.1"),
        port=port,
    )
