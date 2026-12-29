"""The three request formats: OpenAI Chat, Anthropic Messages and OpenAI Responses.

Requests and replies pass through unchanged, so tool-call ids, thinking blocks and cache
marks survive. This package only checks a request and reads what a reply says about itself.

A field is passed on only if it cannot make a call cost more than its hold. Agents send fields we
have never heard of, so an unknown one is left out and named in the reply, not refused. A request
is refused only when leaving something out would change what was asked for.
"""

from .base import Format, Json, Media, Outcome, Turns, clean_text, cost_nanos
from .chat import Chat
from .messages import Messages
from .responses import Responses

FORMATS: tuple[Format, ...] = (Chat(), Messages(), Responses())

__all__ = ["FORMATS", "Format", "Json", "Media", "Outcome", "Turns", "clean_text", "cost_nanos"]
