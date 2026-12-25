"""Exact canonical model identity: one-hop aliases only, never fuzzy."""

import pytest

from heimdall_api.model_identity import (
    ALIASES,
    ModelIdentityError,
    canonical_model_id,
    offer_card_model,
    resolve_model_id,
    validate_aliases,
    validate_offer_aliases,
)


def test_exact_alias_resolves_in_one_hop_and_records_the_alias() -> None:
    alias, canonical = next(iter(ALIASES.items()))
    resolved = resolve_model_id(alias)
    assert resolved.requested == alias
    assert resolved.resolved == canonical
    assert resolved.alias_used == alias
    assert resolved.aliased is True
    assert canonical_model_id(alias) == canonical
    assert canonical_model_id(canonical) == canonical


def test_no_fuzzy_case_prefix_date_version_or_display_matching() -> None:
    alias, canonical = next(iter(ALIASES.items()))
    for name in (
        "Claude",
        alias.upper(),
        alias.capitalize(),
        alias.split("-")[0],
        canonical.rsplit("-", 1)[0],
        f"{canonical}-20260101",
        "claude",
        "anthropic",
    ):
        resolved = resolve_model_id(name)
        assert (resolved.resolved, resolved.alias_used) == (name, None), name


def test_routing_names_are_never_model_aliases_or_leaves() -> None:
    for name in ("auto", "auto:best", "auto:balanced", "auto:save"):
        resolved = resolve_model_id(name)
        assert (resolved.resolved, resolved.alias_used) == (name, None)


def test_alias_map_rejects_cycles_chains_self_aliases_and_routing_names() -> None:
    validate_aliases(ALIASES)
    for broken in (
        {"a": "a"},
        {"a": "b", "b": "c"},
        {"a": "b", "b": "a"},
        {"auto": "anthropic/claude-opus-5.6"},
        {"a": "auto"},
        {"": "anthropic/claude-opus-5.6"},
        {"a": ""},
    ):
        with pytest.raises(ModelIdentityError):
            validate_aliases(broken)


def test_offer_identity_map_is_exact_and_empty_by_default() -> None:
    assert offer_card_model("openai", "anything") is None
    validate_offer_aliases({("openai", "offer"): "openai/gpt-6.2-sol"})
    with pytest.raises(ModelIdentityError):
        validate_offer_aliases({("openai", "offer"): "gpt-6.2-sol"})
    with pytest.raises(ModelIdentityError):
        validate_offer_aliases({("", "offer"): "openai/gpt-6.2-sol"})
    with pytest.raises(ModelIdentityError):
        validate_offer_aliases({("openai", "offer"): "anthropic/claude-opus-5.6"})
    with pytest.raises(ModelIdentityError):
        validate_offer_aliases({("openai", "offer"): "openai"})
