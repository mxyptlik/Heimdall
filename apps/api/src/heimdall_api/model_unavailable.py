"""Tell a refusal of one model apart from a refusal of the key, the account or the address."""

import json
import re
from typing import Any

_STATUSES = frozenset({400, 401, 403, 404, 410})
_CODES = frozenset({"model_not_found"})
# A model id has at least one digit or separator, so "model field not found" names none.
_ID = r"[`'\"]?[\w.:/-]*[\d/:-][\w.:/-]*?[`'\"]?"
_NAMED = re.compile(
    rf"\bmodels?(?:/|:?\s+){_ID}\s+"
    r"(?:is no longer available|(?:is |was )?not found|does not exist|is not available"
    r"|is not supported(?!\s+(?:with|for|in|on|when)\b)"
    r"|(?:has been|is|was) (?:retired|decommissioned))",
    re.IGNORECASE,
)
# Anthropic names only the model; OpenRouter says that nobody hosts it at all.
_ONLY_NAMED = re.compile(r"model: [\w.:/-]+|no endpoints found for [\w.:/-]+?\.?", re.IGNORECASE)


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


def model_unavailable(status: int | None, body: object = None, reason: str | None = None) -> bool:
    """Whether the refusal clearly says this one model cannot be used with this key.

    A status alone never counts: a wrong base URL answers 404 for every model.
    """
    if status not in _STATUSES:
        return False
    codes, message = _error(body)
    if any(isinstance(code, str) and code in _CODES for code in codes):
        return True
    said = (message or reason or "").strip()
    return bool(_NAMED.search(said) or _ONLY_NAMED.fullmatch(said))
