"""Tell a refusal of one model apart from a refusal of the key, the account or the address."""

import json
import re
from typing import Any

from .errors import ApiError
from .offer_catalog import ModelOffers

_STATUSES = frozenset({400, 401, 403, 404, 410})
_CODES = frozenset({"model_not_found"})
# Only a message that starts by naming the model is read. Text further in may be anything,
# the caller's own words included. What follows the phrase must not narrow it to an endpoint or
# a feature; Google's "for API version" is how it says that a model id does not exist.
_NAMED = re.compile(
    r"(?:(?:the |this )?(?:requested )?model:?\s+[`'\"]?|[`'\"]?(?=models/))"
    r"(?P<model>[\w.:/-]+?)[`'\"]?\s+"
    r"(?:is no longer available|(?:is |was )?not found|does not exist|is not available"
    r"|is not supported|(?:has been|is|was) (?:retired|decommissioned))"
    r"(?=\s*(?:$|[.!](?:\s|$))| to (?:new users|you)\b| for API version\b"
    r"| or you do not have access\b)",
    re.IGNORECASE,
)
# Anthropic names only the model; OpenRouter says that nobody hosts it at all.
_ONLY_NAMED = re.compile(
    r"(?:model: |no endpoints found for )(?P<model>[\w.:/-]+?)\.?", re.IGNORECASE
)


def _same(named: str, sent: str) -> bool:
    """Whether both name one model, allowing a "models/" or maker prefix on either."""
    one, other = (name.lower().removeprefix("models/") for name in (named, sent))
    return one == other or one.endswith(f"/{other}") or other.endswith(f"/{one}")


def _error(body: object) -> tuple[list[object], str | None]:
    """The error's codes and message, from the shapes the providers write."""
    data: Any = body
    if isinstance(data, bytes | str):
        try:
            data = json.loads(data)
        except (ValueError, RecursionError):
            return [], None
    if isinstance(data, list) and data:  # Google's OpenAI-style address wraps it in a list.
        data = data[0]
    if not isinstance(data, dict):
        return [], None
    error = data.get("error")
    if not isinstance(error, dict):
        error = data
    message = error.get("message")
    return [error.get("code"), error.get("type")], message if isinstance(message, str) else None


def model_unavailable(
    status: int | None, sent: str | None, body: object = None, reason: str | None = None
) -> bool:
    """Whether the refusal clearly says the model ``sent`` cannot be used with this key.

    A status alone never counts: a wrong base URL answers 404 for every model. Nor does the
    wording of a 400, which is about the request and often repeats it.
    """
    if status not in _STATUSES:
        return False
    codes, message = _error(body)
    if any(isinstance(code, str) and code in _CODES for code in codes):
        return True
    if status == 400 or not sent:
        return False
    said = (message or reason or "").strip()
    found = _NAMED.match(said) or _ONLY_NAMED.fullmatch(said)
    return found is not None and _same(found["model"], sent)


class ModelWaiting(ApiError):
    """The "busy" answer for a model that a connection is only resting."""

    def __init__(self, message: str, *, retry_after: int, group: ModelOffers | None) -> None:
        super().__init__(429, "PROVIDER_BUSY", message, retry_after=retry_after)
        self.group = group
        """Every offer of the model, those on the resting connections included."""
