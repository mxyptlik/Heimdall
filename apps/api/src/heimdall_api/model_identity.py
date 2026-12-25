"""Exact model identities, and the small reviewed maps that may point at them.

The scorecard card's ``model_id`` is canonical. A request may name a model by an
exact alias listed in :data:`ALIASES`; the alias is followed for exactly one hop to a
canonical model id. There is no fuzzy matching: letter case, prefixes, release dates,
version numbers and display names are never rewritten. A display name such as
``"Claude"`` is simply an unknown model.
"""

import re
from collections.abc import Mapping
from dataclasses import dataclass

ROUTING_MODES: frozenset[str] = frozenset({"auto", "auto:best", "auto:balanced", "auto:save"})
"""Request modes, never model policy leaves and never aliases."""


class ModelIdentityError(ValueError):
    """A coded alias map is malformed."""


@dataclass(frozen=True)
class ResolvedModel:
    """What the caller asked for and the canonical model it means."""

    requested: str
    resolved: str
    alias_used: str | None = None

    @property
    def aliased(self) -> bool:
        return self.alias_used is not None


ALIASES: Mapping[str, str] = {
    # Exact short provider slugs. They map to the scorecard card's canonical model_id.
    "claude-opus-5.6": "anthropic/claude-opus-5.6",
    "claude-sonnet-5.6": "anthropic/claude-sonnet-5.6",
    "claude-haiku-5.5": "anthropic/claude-haiku-5.5",
    "gpt-6.2-sol": "openai/gpt-6.2-sol",
    "gpt-5.6-sol": "openai/gpt-5.6-sol",
    "gpt-5": "openai/gpt-5",
    "claude-sonnet-4.6": "anthropic/claude-sonnet-4.6",
    "claude-opus-5": "anthropic/claude-opus-5",
    "gemini-3.8-flash": "google/gemini-3.8-flash",
    "deepseek-v4.1-flash": "deepseek/deepseek-v4.1-flash",
}
"""One exact alias for each canonical id. One hop only; no chains or cycles."""


def validate_aliases(aliases: Mapping[str, str]) -> None:
    """Reject empty names, routing names, self-aliases, chains and cycles."""
    for alias, canonical in aliases.items():
        if not isinstance(alias, str) or not alias.strip():
            raise ModelIdentityError("a model alias must be a non-empty string")
        if not isinstance(canonical, str) or not canonical.strip():
            raise ModelIdentityError(f"alias {alias!r} must point to a non-empty model id")
        if alias in ROUTING_MODES:
            raise ModelIdentityError(f"routing mode {alias!r} cannot be a model alias")
        if canonical in ROUTING_MODES:
            raise ModelIdentityError(f"alias {alias!r} cannot point to routing mode {canonical!r}")
        if alias == canonical:
            raise ModelIdentityError(f"alias {alias!r} points to itself")
    for alias, canonical in aliases.items():
        if canonical in aliases:
            raise ModelIdentityError(
                f"alias {alias!r} chains to alias {canonical!r}; aliases are one hop only"
            )


validate_aliases(ALIASES)


def resolve_model_id(model: str, aliases: Mapping[str, str] = ALIASES) -> ResolvedModel:
    """Resolve an exact alias for one hop, or return the name unchanged.

    Routing names (``auto`` and the ``auto:*`` modes) are returned unchanged so a policy
    can never turn them into leaves.
    """
    if model in ROUTING_MODES:
        return ResolvedModel(model, model, None)
    canonical = aliases.get(model)
    if canonical is None:
        return ResolvedModel(model, model, None)
    return ResolvedModel(model, canonical, model)


def canonical_model_id(model: str, aliases: Mapping[str, str] = ALIASES) -> str:
    """The canonical model id for an exact alias or canonical name."""
    return resolve_model_id(model, aliases).resolved


OFFER_MODEL_ALIASES: Mapping[tuple[str, str], str] = {}
"""Exact (offer connection provider, offer id) -> scorecard card model_id overrides.

Empty by default: strict :mod:`heimdall_api.offer_matching` remains the only matching
rule unless a proven real provider mismatch is reviewed and added here.
"""


def validate_offer_aliases(aliases: Mapping[tuple[str, str], str]) -> None:
    for key, model_id in aliases.items():
        if not (isinstance(key, tuple) and len(key) == 2):
            raise ModelIdentityError("an offer alias is keyed by (provider, offer_id)")
        provider, offer_id = key
        if not isinstance(provider, str) or not provider.strip():
            raise ModelIdentityError("an offer alias needs a provider")
        if not isinstance(offer_id, str) or not offer_id.strip():
            raise ModelIdentityError("an offer alias needs an offer id")
        if not isinstance(model_id, str) or not model_id.strip():
            raise ModelIdentityError("an offer alias must point to a canonical model id")
        if model_id in ALIASES:
            raise ModelIdentityError(
                f"offer alias {key!r} must point to a canonical model id, not alias {model_id!r}"
            )
        owner, slash, _ = model_id.partition("/")
        if not slash or owner != provider:
            raise ModelIdentityError(
                f"offer alias {key!r} must point to a model id of provider {provider!r}"
            )


validate_offer_aliases(OFFER_MODEL_ALIASES)


_CLAUDE = re.compile(r"claude-([a-z]+)-(\d{1,2})-(\d{1,2})")


def offer_card_model(
    provider: str, offer_id: str, aliases: Mapping[tuple[str, str], str] = OFFER_MODEL_ALIASES
) -> str | None:
    """The canonical card model id for this exact offer, or None.

    Anthropic writes claude-opus-5-6 where the cards write claude-opus-5.6. That one spelling is
    changed by rule, so new models need no entry. Dated and other names are left alone, and the
    caller still needs exactly one card with the result.
    """
    if (provider, offer_id) in aliases:
        target = aliases[provider, offer_id]
        return target if target.startswith(f"{provider}/") else None
    if provider == "anthropic" and (found := _CLAUDE.fullmatch(offer_id)):
        name, major, minor = found.groups()
        return f"anthropic/claude-{name}-{major}.{minor}"
    return None
