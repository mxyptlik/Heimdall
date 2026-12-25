"""The reads of every provider connection's public model list.

Only connections that can actually serve a request belong here. models.dev is a metadata catalog
used by `models_dev.fill_gaps`, not a provider, so it is deliberately not a Source.
"""

from collections.abc import Callable
from datetime import datetime
from typing import Any, Literal, NamedTuple

from ..offer import Offer
from . import anthropic, google, models_dev, openai, opencode, openrouter, vercel
from ._common import Reading

Auth = Literal["none", "bearer", "anthropic", "google"]


class Source(NamedTuple):
    connection: str
    url: str
    reader: Callable[[Any, datetime], Reading]
    needs_key: bool = False
    """This list address needs an API key."""
    auth: Auth = "none"
    """How the key is sent when a list address needs one."""

    def read(self, reply: Any, read_at: datetime) -> Reading:
        return self.reader(reply, read_at)


SOURCES: tuple[Source, ...] = (
    Source("openrouter", openrouter.URL, openrouter.read_models),
    Source("opencode-go", opencode.GO_URL, opencode.read_go),
    Source("opencode-zen", opencode.ZEN_URL, opencode.read_zen),
    Source("anthropic", anthropic.URL, anthropic.read_models, True, "anthropic"),
    Source("openai", openai.URL, openai.read_models, True, "bearer"),
    Source("google-ai-studio", google.URL, google.read_models, True, "google"),
    Source("vercel", vercel.URL, vercel.read_models),
)

BY_CONNECTION: dict[str, Source] = {source.connection: source for source in SOURCES}

__all__ = ["BY_CONNECTION", "Offer", "Reading", "SOURCES", "Source", "models_dev"]
