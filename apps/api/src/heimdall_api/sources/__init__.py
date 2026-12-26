"""The reads of every provider connection's public model list.

Only connections that can actually serve a request belong here. `REFERENCES`
are not providers: they only fill what a provider's own list leaves out, in `fill.py`.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal, NamedTuple

from ..offer import Offer
from . import (
    anthropic,
    fill,
    google,
    model_prices,
    models_dev,
    openai,
    opencode,
    openrouter,
    vercel,
)
from ._common import Paging, Reading

Auth = Literal["none", "bearer", "anthropic", "google"]


class Source(NamedTuple):
    connection: str
    url: str
    reader: Callable[[Any, datetime], Reading]
    needs_key: bool = False
    """This list address needs an API key."""
    auth: Auth = "none"
    """How the key is sent when a list address needs one."""
    follow: Callable[[Any, datetime], tuple[str, str]] | None = None
    """Set when the address only names the real list: its address and SHA-256."""
    paging: Paging | None = None
    """Set when the list comes in pages."""

    def read(self, reply: Any, read_at: datetime) -> Reading:
        return self.reader(reply, read_at)


SOURCES: tuple[Source, ...] = (
    Source("openrouter", openrouter.URL, openrouter.read_models),
    Source("opencode-go", opencode.GO_URL, opencode.read_go),
    Source("opencode-zen", opencode.ZEN_URL, opencode.read_zen),
    Source(
        "anthropic",
        anthropic.URL,
        anthropic.read_models,
        True,
        "anthropic",
        paging=anthropic.PAGING,
    ),
    Source("openai", openai.URL, openai.read_models, True, "bearer"),
    Source(
        "google-ai-studio",
        google.URL,
        google.read_models,
        True,
        "google",
        paging=google.PAGING,
    ),
    Source("vercel", vercel.URL, vercel.read_models),
)

REFERENCES: tuple[Source, ...] = (
    Source(
        model_prices.CONNECTION, model_prices.URL, fill.read_prices, follow=model_prices.snapshot
    ),
    Source(models_dev.CONNECTION, models_dev.URL, fill.read_facts),
)

BY_CONNECTION: dict[str, Source] = {source.connection: source for source in SOURCES}

__all__ = ["BY_CONNECTION", "REFERENCES", "Offer", "Reading", "SOURCES", "Source", "models_dev"]
