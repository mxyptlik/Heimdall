"""Typed shapes and result wrappers for the Heimdall Python SDK (T048).

The Python SDK mirrors the TypeScript SDK's public semantics without reusing
server code: typed request/result mappings, an explicit ok/error result union,
and stream chunks. Request and result payloads stay mapping-typed because the
wire contract is owned by the language-neutral JSON Schema, not by this
package.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generic, Mapping, Sequence, TypedDict, TypeVar, Union

SDK_VERSION = "1.0.0"

T = TypeVar("T")


class ContentBlock(TypedDict, total=False):
    type: str
    text: str


class Message(TypedDict):
    role: str
    content: Sequence[ContentBlock]


class RouteRequest(TypedDict, total=False):
    applicationProfile: str
    policyRef: str
    messages: Sequence[Message]
    toolSelection: Mapping[str, Any]
    outputSchema: Mapping[str, Any]
    priorState: Mapping[str, Any]


class RouteResult(TypedDict, total=False):
    decisionId: str
    candidateId: str
    selectedToolIds: Sequence[str]
    rankedFallbacks: Sequence[str]
    reasonCodes: Sequence[str]
    dependencyVersions: Mapping[str, str]
    routingState: Mapping[str, Any]
    retention: Mapping[str, Any]


class InvocationResult(TypedDict, total=False):
    """Aggregated JSON invocation envelope (native protocol).

    ``status`` is ``completed`` or ``interrupted``. An ``interrupted`` result
    preserves a delivered ``events`` prefix and must never be presented as a
    successful completion. ``usage`` is present only when the provider reported
    it.
    """

    status: str
    candidateId: str
    events: Sequence[Mapping[str, Any]]
    usage: Mapping[str, Any]
    attemptsUsed: int


class ToolDefinition(TypedDict, total=False):
    id: str
    description: str
    inputSchema: Mapping[str, Any]
    sideEffect: str
    version: str
    essential: bool


class ToolSelectionResult(TypedDict, total=False):
    selected: Sequence[ToolDefinition]
    omitted: Sequence[Mapping[str, str]]
    schemaDigest: str


class OutcomeLabel:
    """Accepted outcome labels, matching the TypeScript SDK union."""

    TESTS_PASSED = "tests_passed"
    TESTS_FAILED = "tests_failed"
    TYPECHECK_PASSED = "typecheck_passed"
    TYPECHECK_FAILED = "typecheck_failed"
    LINT_PASSED = "lint_passed"
    LINT_FAILED = "lint_failed"
    PATCH_ACCEPTED = "patch_accepted"
    PATCH_REJECTED = "patch_rejected"
    COMPLETED = "completed"
    FAILED = "failed"
    CORRECTED = "corrected"


@dataclass(frozen=True)
class SdkResult(Generic[T]):
    """Successful SDK operation."""

    value: T
    ok: bool = True


@dataclass(frozen=True)
class SdkError:
    """Failed SDK operation: a typed Heimdall error plus the HTTP status."""

    code: str
    message: str
    retryable: bool
    certainty: str
    status: int
    ok: bool = False


SdkResponse = Union[SdkResult[T], SdkError]


@dataclass(frozen=True)
class StreamChunk:
    """One parsed SSE event with its raw payload for debugging."""

    event: Mapping[str, Any]
    raw: str
