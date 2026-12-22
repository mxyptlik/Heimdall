"""Settings from the environment. Anything missing or malformed stops start-up."""

import json
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

from .money import usd_to_nanos


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Model:
    id: str
    input_nanos_per_million: int
    output_nanos_per_million: int
    cache_write_nanos_per_million: int
    context_tokens: int
    max_output_tokens: int


@dataclass(frozen=True)
class Settings:
    database_url: str = field(repr=False)
    api_key: str = field(repr=False)
    provider_key: str = field(repr=False)
    workspace_id: str
    cap_nanos: int
    models: Mapping[str, Model]
    provider_url: str
    provider_timeout_s: float
    provider_idle_s: float
    host: str
    port: int


def load_models(path: Path) -> dict[str, Model]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"), parse_float=Decimal)
        models = [
            Model(
                id=str(item["id"]),
                input_nanos_per_million=usd_to_nanos(
                    str(item["input_usd_per_million"]), round_up=True
                ),
                output_nanos_per_million=usd_to_nanos(
                    str(item["output_usd_per_million"]), round_up=True
                ),
                cache_write_nanos_per_million=usd_to_nanos(
                    str(item.get("cache_write_usd_per_million", item["input_usd_per_million"])),
                    round_up=True,
                ),
                context_tokens=int(item["context_tokens"]),
                max_output_tokens=int(item["max_output_tokens"]),
            )
            for item in raw["models"]
        ]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ConfigError(f"cannot read the model list: {type(exc).__name__}") from exc
    if not models or len({m.id for m in models}) != len(models):
        raise ConfigError("the model list must be non-empty with unique ids")
    if any(m.context_tokens < 1 or m.max_output_tokens < 1 for m in models):
        raise ConfigError("model token limits must be positive")
    return {m.id: m for m in models}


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
    return Settings(
        database_url=need("HEIMDALL_DATABASE_URL"),
        api_key=api_key,
        provider_key=need("OPENROUTER_API_KEY"),
        workspace_id=need("HEIMDALL_WORKSPACE_ID"),
        cap_nanos=cap,
        models=load_models(Path(need("HEIMDALL_MODELS_FILE"))),
        provider_url=env.get("HEIMDALL_PROVIDER_URL", "https://openrouter.ai/api/v1").rstrip("/"),
        provider_timeout_s=timeout,
        provider_idle_s=idle,
        host=env.get("HEIMDALL_HOST", "127.0.0.1"),
        port=port,
    )
