"""Workspace and key connection policies, and the stable provider target names.

Targets name a provider or a static provider group, never a connection UUID or a model
maker. ``opencode`` is the one static group today: OpenCode Go and OpenCode Zen.
"""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

ConnectionMode = Literal["any", "prefer", "only"]
TargetKind = Literal["provider", "provider_group"]
CONNECTION_MODES: tuple[ConnectionMode, ...] = ("any", "prefer", "only")


@dataclass(frozen=True)
class ProviderGroup:
    id: str
    name: str
    description: str
    providers: tuple[str, ...]


PROVIDER_GROUPS: Mapping[str, ProviderGroup] = {
    "opencode": ProviderGroup(
        id="opencode",
        name="OpenCode",
        description="OpenCode Go and OpenCode Zen",
        providers=("opencode-go", "opencode-zen"),
    ),
}


class ConnectionTargetError(ValueError):
    """A connection target or policy is malformed or names an unknown provider."""


@dataclass(frozen=True)
class ConnectionTarget:
    kind: TargetKind
    id: str

    def as_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "id": self.id}


@dataclass(frozen=True)
class PolicyMatch:
    """How the connection policy affected one chosen provider."""

    effect: str
    rank: int | None = None
    target: dict[str, str] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {"effect": self.effect, "rank": self.rank, "target": self.target}


def public_provider_groups() -> list[dict[str, Any]]:
    return [
        {
            "id": group.id,
            "name": group.name,
            "description": group.description,
            "providers": list(group.providers),
        }
        for group in PROVIDER_GROUPS.values()
    ]


def _known_target(kind: str, target_id: str) -> bool:
    if kind == "provider":
        from .connections import BY_ID

        return target_id in BY_ID
    if kind == "provider_group":
        return target_id in PROVIDER_GROUPS
    return False


def _checked_target(kind: Any, target_id: Any, *, known: bool) -> ConnectionTarget:
    if kind == "provider":
        checked_kind: TargetKind = "provider"
    elif kind == "provider_group":
        checked_kind = "provider_group"
    else:
        raise ConnectionTargetError(
            "A connection target's kind must be 'provider' or 'provider_group'."
        )
    if not isinstance(target_id, str) or not target_id.strip() or len(target_id) > 100:
        raise ConnectionTargetError("A connection target needs an id.")
    if known and not _known_target(checked_kind, target_id):
        if checked_kind == "provider_group":
            known_groups = ", ".join(sorted(PROVIDER_GROUPS))
            raise ConnectionTargetError(
                f"There is no provider group named {target_id!r}. Known groups: {known_groups}."
            )
        raise ConnectionTargetError(f"There is no provider named {target_id!r}.")
    return ConnectionTarget(checked_kind, target_id)


def _target(value: Any, *, known: bool) -> ConnectionTarget:
    if isinstance(value, ConnectionTarget):
        return _checked_target(value.kind, value.id, known=known)
    if isinstance(value, Mapping):
        if set(value) != {"kind", "id"}:
            raise ConnectionTargetError("A connection target must have exactly 'kind' and 'id'.")
        return _checked_target(value.get("kind"), value.get("id"), known=known)
    raise ConnectionTargetError("A connection target must be an object with 'kind' and 'id'.")


def parse_targets(value: Any, *, known: bool = True) -> tuple[ConnectionTarget, ...]:
    """Strictly read a list of targets, keeping first-seen order and removing exact repeats."""
    if value is None:
        return ()
    if isinstance(value, (str, bytes, Mapping)) or not isinstance(value, Sequence):
        raise ConnectionTargetError("Connection targets must be a list.")
    found: list[ConnectionTarget] = []
    seen: set[tuple[str, str]] = set()
    for item in value:
        target = _target(item, known=known)
        key = (target.kind, target.id)
        if key in seen:
            continue
        seen.add(key)
        found.append(target)
    return tuple(found)


def read_targets(value: Any) -> tuple[ConnectionTarget, ...]:
    """Read stored JSONB targets; unknown future names stay in place so policy fails closed.

    A valid empty list means unrestricted within the workspace's own policy. Malformed stored
    values raise instead of reading as "no narrowing", so a corrupt allowlist never widens.
    """
    if value is None or value == "":
        return ()
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise ConnectionTargetError("Stored connection targets are not valid JSON.") from exc
    if value is None:
        raise ConnectionTargetError("Stored connection targets must be a list.")
    try:
        return parse_targets(value, known=False)
    except ConnectionTargetError as exc:
        raise ConnectionTargetError(f"Stored connection targets are malformed: {exc}") from exc


def target_providers(target: ConnectionTarget) -> tuple[str, ...]:
    if target.kind == "provider":
        from .connections import BY_ID

        return (target.id,) if target.id in BY_ID else ()
    group = PROVIDER_GROUPS.get(target.id)
    return () if group is None else group.providers


def expand_targets(targets: Sequence[ConnectionTarget]) -> tuple[str, ...]:
    """Provider ids named by the targets, in target order, without repeats."""
    found: list[str] = []
    seen: set[str] = set()
    for target in targets:
        for provider in target_providers(target):
            if provider not in seen:
                seen.add(provider)
                found.append(provider)
    return tuple(found)


def ranked_targets(
    targets: Sequence[ConnectionTarget],
) -> dict[str, tuple[int, ConnectionTarget]]:
    """Provider id -> (1-based target rank, first target that names it)."""
    found: dict[str, tuple[int, ConnectionTarget]] = {}
    for rank, target in enumerate(targets, 1):
        for provider in target_providers(target):
            found.setdefault(provider, (rank, target))
    return found


@dataclass(frozen=True)
class ConnectionPolicy:
    """The effective connection policy for a request: workspace mode and key narrowing."""

    mode: ConnectionMode = "any"
    targets: tuple[ConnectionTarget, ...] = ()
    key_targets: tuple[ConnectionTarget, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "targets",
            tuple(
                item if isinstance(item, ConnectionTarget) else _target(item, known=False)
                for item in self.targets
            ),
        )
        object.__setattr__(
            self,
            "key_targets",
            tuple(
                item if isinstance(item, ConnectionTarget) else _target(item, known=False)
                for item in self.key_targets
            ),
        )

    @property
    def allowed_providers(self) -> frozenset[str] | None:
        """The hard provider allowlist, or None when every provider is allowed."""
        allowed: frozenset[str] | None = None
        if self.mode == "only":
            allowed = frozenset(expand_targets(self.targets))
        if self.key_targets:
            narrowed = frozenset(expand_targets(self.key_targets))
            allowed = narrowed if allowed is None else allowed & narrowed
        return allowed

    @property
    def preferred(self) -> dict[str, tuple[int, ConnectionTarget]]:
        return ranked_targets(self.targets) if self.mode == "prefer" else {}

    def allows(self, provider: str) -> bool:
        allowed = self.allowed_providers
        return allowed is None or provider in allowed

    def match(self, provider: str) -> PolicyMatch:
        """Which target and rank applied to this provider, and what effect it had."""
        if self.mode == "prefer":
            found = self.preferred.get(provider)
            if found is None:
                return PolicyMatch("fallback")
            return PolicyMatch("preferred", found[0], found[1].as_dict())
        if self.mode == "only":
            for rank, target in enumerate(self.targets, 1):
                if provider in target_providers(target):
                    return PolicyMatch("only", rank, target.as_dict())
            return PolicyMatch("only")
        if self.key_targets:
            for rank, target in enumerate(self.key_targets, 1):
                if provider in target_providers(target):
                    return PolicyMatch("only", rank, target.as_dict())
        return PolicyMatch("any")

    def describe(self) -> dict[str, Any]:
        allowed = self.allowed_providers
        return {
            "mode": self.mode,
            "targets": [target.as_dict() for target in self.targets],
            "key_targets": [target.as_dict() for target in self.key_targets],
            "key_restricted": bool(self.key_targets),
            "allowed_providers": None if allowed is None else sorted(allowed),
        }


def validate_workspace_policy(
    mode: str, targets: Any, *, known: bool = True
) -> tuple[ConnectionMode, tuple[ConnectionTarget, ...]]:
    """Validate a workspace connection_mode and its ordered targets."""
    if mode == "any":
        checked: ConnectionMode = "any"
    elif mode == "prefer":
        checked = "prefer"
    elif mode == "only":
        checked = "only"
    else:
        raise ConnectionTargetError("connection_mode must be 'any', 'prefer' or 'only'.")
    parsed = parse_targets(targets, known=known)
    if checked == "any" and parsed:
        raise ConnectionTargetError(
            "connection_targets must be empty when connection_mode is 'any'."
        )
    if checked in ("prefer", "only") and not parsed:
        raise ConnectionTargetError(
            f"connection_targets must have at least one target when connection_mode is '{checked}'."
        )
    return checked, parsed


def public_providers_for(allowed: frozenset[str] | None) -> list[dict[str, Any]]:
    from .connections import public_providers

    shown = public_providers()
    return [item for item in shown if allowed is None or item["id"] in allowed]


def public_groups_for(allowed: frozenset[str] | None) -> list[dict[str, Any]]:
    return [
        group
        for group in public_provider_groups()
        if allowed is None or set(group["providers"]) <= allowed
    ]


def connection_target_choices(allowed: frozenset[str] | None) -> list[dict[str, Any]]:
    """Selectable provider and provider-group targets within an optional allowlist."""
    choices: list[dict[str, Any]] = [
        {"kind": "provider", **item} for item in public_providers_for(allowed)
    ]
    choices.extend({"kind": "provider_group", **item} for item in public_groups_for(allowed))
    return choices


def initial_targets(targets: Sequence[ConnectionTarget], provider: str) -> ConnectionTarget | None:
    """The first target that names this provider, if any."""
    for target in targets:
        if provider in target_providers(target):
            return target
    return None
