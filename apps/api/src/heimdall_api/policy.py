"""Frozen policy snapshots and plain-English explanations for decisions and receipts."""

from typing import Any

from .access import Key
from .choosing import ConnectionChoice
from .connection_policy import ConnectionPolicy, ConnectionTargetError, read_targets
from .errors import ApiError
from .model_identity import canonical_model_id
from .preferences import Preferences


def _target_text(target: dict[str, str] | None) -> str:
    if target is None:
        return "none"
    return f"{target['kind']}:{target['id']}"


def _targets_text(targets: list[dict[str, str]]) -> str:
    return ", ".join(_target_text(target) for target in targets) or "none"


def key_narrowing(key: Key) -> dict[str, Any]:
    """The flags showing whether and how a key narrowed the workspace policy."""
    model_ids = sorted(canonical_model_id(model) for model in key.models)
    try:
        connected = read_targets(key.connection_targets)
    except ConnectionTargetError as exc:
        raise ApiError(
            403, "KEY_HAS_NO_CONNECTION", "This key's saved connection targets are not valid."
        ) from exc
    targets = [target.as_dict() for target in connected]
    return {
        "narrowed": bool(model_ids or targets),
        "models": bool(model_ids),
        "connection_targets": bool(targets),
        "model_ids": model_ids,
        "connection_target_ids": targets,
    }


def policy_snapshot(
    chosen: Preferences,
    key: Key,
    *,
    requested_model: str,
    resolved_model: str | None,
    alias_used: str | None,
    connection_policy: ConnectionPolicy,
    connection_choice: ConnectionChoice | None = None,
) -> dict[str, Any]:
    """A small, secret-free copy of the policy in force when the decision was made."""
    allowed = connection_policy.allowed_providers
    narrowed = key_narrowing(key)
    choice = connection_choice
    return {
        "model_mode": chosen.model_mode,
        "pinned_model": chosen.pinned_model,
        "models": sorted(chosen.models),
        "blocked": sorted(chosen.blocked),
        "no_training": chosen.no_training,
        "connection_mode": connection_policy.mode,
        "connection_targets": [target.as_dict() for target in connection_policy.targets],
        "connection_key_targets": [target.as_dict() for target in connection_policy.key_targets],
        "connection_allowed_providers": None if allowed is None else sorted(allowed),
        "connection_provider": None if choice is None else choice.provider_id,
        "matched_target": None if choice is None else choice.policy_target,
        "matched_effect": None if choice is None else choice.policy_effect,
        "matched_rank": None if choice is None else choice.policy_rank,
        "key_narrowing": narrowed,
        "requested_model": requested_model,
        "resolved_model": resolved_model,
        "alias_used": alias_used,
    }


def policy_why(snapshot: dict[str, Any]) -> str:
    """Explain the frozen policy in plain words. Never includes request text or secrets."""
    model_mode = snapshot["model_mode"]
    if model_mode == "pinned":
        parts = [f"Model policy: pinned to {snapshot['pinned_model']}."]
    elif model_mode == "only":
        parts = [f"Model policy: only these models: {', '.join(snapshot['models'])}."]
    else:
        parts = ["Model policy: automatic across the allowed models."]
    if snapshot["blocked"]:
        parts.append(f"Blocked models: {', '.join(snapshot['blocked'])}.")

    mode = snapshot["connection_mode"]
    targets = _targets_text(snapshot["connection_targets"])
    if mode == "prefer":
        parts.append(
            f"Connection policy: prefer {targets} in order; other allowed connections are the"
            " fallback tier."
        )
    elif mode == "only":
        parts.append(f"Connection policy: only {targets}.")
    else:
        parts.append("Connection policy: any allowed connection.")
    if snapshot["connection_key_targets"]:
        parts.append(
            f"Key connection narrowing: only {_targets_text(snapshot['connection_key_targets'])}."
        )
    if snapshot["matched_effect"] is not None:
        target = _target_text(snapshot["matched_target"])
        rank = snapshot["matched_rank"]
        where = f" at rank {rank}" if rank is not None else ""
        parts.append(
            f"Connection policy effect: {snapshot['matched_effect']} (target {target}{where})."
        )
        if snapshot["matched_effect"] == "fallback":
            parts.append("No preferred connection was eligible, so the fallback tier was used.")
    if snapshot["connection_provider"] is not None:
        parts.append(f"Served through provider {snapshot['connection_provider']}.")

    narrowed = snapshot["key_narrowing"]
    if narrowed["models"]:
        parts.append(f"Key model narrowing: only {', '.join(narrowed['model_ids'])}.")
    if narrowed["connection_targets"]:
        parts.append(
            f"Key connection narrowing: only {_targets_text(narrowed['connection_target_ids'])}."
        )

    requested, resolved = snapshot["requested_model"], snapshot["resolved_model"]
    if snapshot["alias_used"]:
        parts.append(f"Requested model {requested} resolved by exact alias to {resolved}.")
    elif resolved is not None and requested != resolved:
        parts.append(f"Requested {requested}; resolved model {resolved}.")
    return " ".join(parts)
