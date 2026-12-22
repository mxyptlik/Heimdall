"""Heimdall Python SDK client (T048): sync and async, streaming, typed errors.

Mirrors the TypeScript SDK's public semantics: an explicit ok/error result
union, the same error mapping table (shared parity fixture), the same SSE
parsing rules, cooperative cancellation, and timeout mapping. Stdlib only, so
a fresh environment installs and runs it without extra dependencies.

Parity rules (asserted by tests in both languages against
``sdk/parity/error-mapping.v1.json``):

- A parseable error body wins for code and message.
- ``retryable`` derives from the HTTP status (>= 500), never from the body.
- Unparseable bodies fall back to INVALID_REQUEST with ``HTTP <status>``.
- Cancellation maps to CANCELLED (499, non-retryable); timeouts map to
  DEADLINE_EXCEEDED (504, retryable); network failures map to
  PROVIDER_UNAVAILABLE (502, retryable).
- Streaming skips malformed ``data:`` frames, stops at ``data: [DONE]``, and
  yields a single error event when the response status is not ok.
"""

from __future__ import annotations

import asyncio
import json
import threading
import urllib.error
import urllib.request
from typing import Any, Callable, Iterator, Mapping, Optional

from .types import (
    InvocationResult,
    SdkError,
    SdkResponse,
    SdkResult,
    StreamChunk,
    ToolDefinition,
)

DEFAULT_TIMEOUT_MS = 30000
FALLBACK_CODE = "INVALID_REQUEST"


def _read_error_body(error: urllib.error.HTTPError) -> Any:
    try:
        raw = error.read()
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    finally:
        try:
            error.close()
        except Exception:
            pass


def _error_from_http(status: int, payload: Any) -> SdkError:
    """Map an HTTP status and body to the shared error shape."""
    error_obj: Mapping[str, Any] = {}
    if isinstance(payload, Mapping):
        candidate = payload.get("error")
        if isinstance(candidate, Mapping):
            error_obj = candidate
    code = error_obj.get("code")
    message = error_obj.get("message")
    return SdkError(
        code=code if isinstance(code, str) else FALLBACK_CODE,
        message=message if isinstance(message, str) else f"HTTP {status}",
        retryable=status >= 500,
        certainty="not_started",
        status=status,
    )


def _cancelled() -> SdkError:
    return SdkError(
        code="CANCELLED",
        message="Request cancelled",
        retryable=False,
        certainty="not_started",
        status=499,
    )


def _deadline() -> SdkError:
    return SdkError(
        code="DEADLINE_EXCEEDED",
        message="Request timed out",
        retryable=True,
        certainty="not_started",
        status=504,
    )


def _network(message: str) -> SdkError:
    return SdkError(
        code="PROVIDER_UNAVAILABLE",
        message=message,
        retryable=True,
        certainty="not_started",
        status=502,
    )


class SseStream:
    """Synchronous SSE iterator with explicit cancellation.

    Cancellation is cooperative: it is checked before opening the request and
    between frames. A request already in flight is bounded by the timeout, not
    aborted mid-socket (documented limitation shared with the test suite).
    """

    def __init__(
        self,
        client: "HeimdallClient",
        body: Mapping[str, Any],
        timeout_ms: Optional[int],
        cancel_event: Optional[threading.Event],
    ) -> None:
        self._client = client
        self._body = body
        self._timeout_ms = timeout_ms
        self._cancel_event = cancel_event
        self._cancelled = False
        self._response: Any = None

    def __iter__(self) -> Iterator[StreamChunk]:
        return self._iterate()

    def _cancelled_now(self) -> bool:
        return self._cancelled or (
            self._cancel_event is not None and self._cancel_event.is_set()
        )

    def _error_event(self, error: SdkError) -> StreamChunk:
        event = {
            "kind": "error",
            "attempt": "att_00000001",
            "seq": 0,
            "error": {
                "code": error.code,
                "message": error.message,
                "retryable": error.retryable,
                "certainty": error.certainty,
                "status": error.status,
            },
        }
        return StreamChunk(event=event, raw=json.dumps({"error": event["error"]}))

    def _iterate(self) -> Iterator[StreamChunk]:
        if self._cancelled_now():
            yield self._error_event(_cancelled())
            return
        request = self._client._build_request(
            "POST", "/v1/invocations", body=self._body, accept="text/event-stream"
        )
        timeout_s = (
            self._timeout_ms
            if self._timeout_ms is not None
            else self._client.default_timeout_ms
        ) / 1000
        try:
            response = urllib.request.urlopen(request, timeout=timeout_s)
        except urllib.error.HTTPError as error:
            yield self._error_event(_error_from_http(error.code, _read_error_body(error)))
            return
        except TimeoutError:
            yield self._error_event(_deadline())
            return
        except (urllib.error.URLError, OSError) as error:
            if isinstance(getattr(error, "reason", None), TimeoutError):
                yield self._error_event(_deadline())
            else:
                yield self._error_event(_network(str(error)))
            return
        self._response = response
        buffer = ""
        try:
            for raw_line in response:
                if self._cancelled_now():
                    return
                buffer += raw_line.decode("utf-8")
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    trimmed = line.strip()
                    if not trimmed or not trimmed.startswith("data:"):
                        continue
                    data = trimmed[5:].strip()
                    if data == "[DONE]":
                        return
                    try:
                        event = json.loads(data)
                    except json.JSONDecodeError:
                        # Malformed frames are skipped, never guessed at.
                        continue
                    yield StreamChunk(event=event, raw=data)
        finally:
            self.close()

    def cancel(self) -> None:
        self._cancelled = True
        self.close()

    def close(self) -> None:
        if self._response is not None:
            try:
                self._response.close()
            except Exception:
                pass
            self._response = None


class AsyncSseStream:
    """Async wrapper around :class:`SseStream` using a worker thread per step.

    ``__anext__`` runs one blocking read in ``asyncio.to_thread``; cancellation
    sets the shared cancel event and closes the response.
    """

    def __init__(self, stream: SseStream) -> None:
        self._stream = stream
        self._iterator = stream.__iter__()

    def __aiter__(self) -> "AsyncSseStream":
        return self

    async def __anext__(self) -> StreamChunk:
        def step() -> Any:
            try:
                return next(self._iterator)
            except StopIteration:
                return None

        chunk = await asyncio.to_thread(step)
        if chunk is None:
            raise StopAsyncIteration
        return chunk

    async def cancel(self) -> None:
        self._stream.cancel()


class HeimdallClient:
    """Synchronous Heimdall client."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        default_timeout_ms: int = DEFAULT_TIMEOUT_MS,
        default_headers: Optional[Mapping[str, str]] = None,
        urlopen: Optional[Callable[..., Any]] = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.default_timeout_ms = default_timeout_ms
        self.default_headers: dict[str, str] = {
            "Content-Type": "application/json",
            **dict(default_headers or {}),
        }
        self._urlopen = urlopen or urllib.request.urlopen

    # -- request plumbing ---------------------------------------------------

    def _build_request(
        self,
        method: str,
        path: str,
        *,
        body: Optional[Mapping[str, Any]] = None,
        accept: Optional[str] = None,
    ) -> urllib.request.Request:
        headers = dict(self.default_headers)
        headers["Authorization"] = f"Bearer {self.api_key}"
        if accept is not None:
            headers["Accept"] = accept
        data = None if body is None else json.dumps(body).encode("utf-8")
        return urllib.request.Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: Optional[Mapping[str, Any]] = None,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> SdkResponse[Any]:
        if cancel_event is not None and cancel_event.is_set():
            return _cancelled()
        request = self._build_request(method, path, body=body)
        timeout_s = (
            timeout_ms if timeout_ms is not None else self.default_timeout_ms
        ) / 1000
        try:
            response = self._urlopen(request, timeout=timeout_s)
        except urllib.error.HTTPError as error:
            return _error_from_http(error.code, _read_error_body(error))
        except TimeoutError:
            return _deadline()
        except (urllib.error.URLError, OSError) as error:
            if isinstance(getattr(error, "reason", None), TimeoutError):
                return _deadline()
            return _network(str(error))
        try:
            raw = response.read()
        except TimeoutError:
            return _deadline()
        except (urllib.error.URLError, OSError) as error:
            return _network(str(error))
        finally:
            response.close()
        try:
            return SdkResult(value=json.loads(raw.decode("utf-8")))
        except json.JSONDecodeError as error:
            return SdkError(
                code="PROVIDER_PROTOCOL_ERROR",
                message=f"invalid JSON response: {error}",
                retryable=True,
                certainty="not_started",
                status=502,
            )

    # -- public API ---------------------------------------------------------

    def route(
        self,
        request: Mapping[str, Any],
        *,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> SdkResponse[Any]:
        """Prepare a route (dry-run); never invokes a completion provider."""
        return self._request(
            "POST",
            "/v1/routes",
            body=request,
            timeout_ms=timeout_ms,
            cancel_event=cancel_event,
        )

    def invoke(
        self,
        request: Optional[Mapping[str, Any]] = None,
        *,
        prepared_token: Optional[str] = None,
        stream: bool = False,
        idempotency_key: Optional[str] = None,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> Any:
        """Invoke a route (aggregated ``InvocationResult``) or an SSE stream.

        Provide either ``request`` (combined route+invoke) or a
        ``prepared_token`` from a prior route preparation. ``interrupted``
        results carry a delivered prefix and are not successes.
        """
        if request is None and prepared_token is None:
            raise ValueError("invoke requires either a request or a prepared_token")
        body: dict[str, Any] = (
            {"preparedToken": prepared_token} if prepared_token is not None else {"routeRequest": request}
        )
        if idempotency_key is not None:
            body["idempotencyKey"] = idempotency_key
        if stream:
            return SseStream(self, body, timeout_ms, cancel_event)
        return self._request(
            "POST",
            "/v1/invocations",
            body=body,
            timeout_ms=timeout_ms,
            cancel_event=cancel_event,
        )

    def select_tools(
        self,
        *,
        catalog: list[ToolDefinition],
        relevance: Optional[Mapping[str, float]] = None,
        relevance_threshold: Optional[float] = None,
        token_budget: Optional[int] = None,
        enabled: bool = True,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> SdkResponse[Any]:
        body: dict[str, Any] = {"enabled": enabled, "catalog": catalog}
        if relevance is not None:
            body["relevance"] = dict(relevance)
        if relevance_threshold is not None:
            body["relevanceThreshold"] = relevance_threshold
        if token_budget is not None:
            body["tokenBudget"] = token_budget
        return self._request(
            "POST",
            "/v1/tools/select",
            body=body,
            timeout_ms=timeout_ms,
            cancel_event=cancel_event,
        )

    def record_outcome(
        self,
        *,
        event_key: str,
        label: str,
        payload: Mapping[str, Any],
        consent: bool = False,
        decision_id: Optional[str] = None,
        attempt_id: Optional[str] = None,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> SdkResponse[Any]:
        body: dict[str, Any] = {
            "eventKey": event_key,
            "label": label,
            "payload": dict(payload),
            "consent": consent,
        }
        if decision_id is not None:
            body["decisionId"] = decision_id
        if attempt_id is not None:
            body["attemptId"] = attempt_id
        return self._request(
            "POST",
            "/v1/outcomes",
            body=body,
            timeout_ms=timeout_ms,
            cancel_event=cancel_event,
        )

    def list_models(
        self,
        *,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> SdkResponse[Any]:
        return self._request(
            "GET", "/v1/models", timeout_ms=timeout_ms, cancel_event=cancel_event
        )

    def health(
        self,
        *,
        timeout_ms: Optional[int] = None,
        cancel_event: Optional[threading.Event] = None,
    ) -> SdkResponse[Any]:
        return self._request(
            "GET", "/health/ready", timeout_ms=timeout_ms, cancel_event=cancel_event
        )


class AsyncHeimdallClient:
    """Async facade over the synchronous client (stdlib-only, thread-backed)."""

    def __init__(
        self,
        base_url: str,
        api_key: str,
        default_timeout_ms: int = DEFAULT_TIMEOUT_MS,
        default_headers: Optional[Mapping[str, str]] = None,
        urlopen: Optional[Callable[..., Any]] = None,
    ) -> None:
        self._sync = HeimdallClient(
            base_url=base_url,
            api_key=api_key,
            default_timeout_ms=default_timeout_ms,
            default_headers=default_headers,
            urlopen=urlopen,
        )

    async def route(self, request: Mapping[str, Any], **kwargs: Any) -> SdkResponse[Any]:
        return await asyncio.to_thread(self._sync.route, request, **kwargs)

    async def invoke(
        self, request: Optional[Mapping[str, Any]] = None, **kwargs: Any
    ) -> Any:
        if kwargs.get("stream", False):
            stream = await asyncio.to_thread(self._sync.invoke, request, **kwargs)
            return AsyncSseStream(stream)
        return await asyncio.to_thread(self._sync.invoke, request, **kwargs)

    async def select_tools(self, **kwargs: Any) -> SdkResponse[Any]:
        return await asyncio.to_thread(self._sync.select_tools, **kwargs)

    async def record_outcome(self, **kwargs: Any) -> SdkResponse[Any]:
        return await asyncio.to_thread(self._sync.record_outcome, **kwargs)

    async def list_models(self, **kwargs: Any) -> SdkResponse[Any]:
        return await asyncio.to_thread(self._sync.list_models, **kwargs)

    async def health(self, **kwargs: Any) -> SdkResponse[Any]:
        return await asyncio.to_thread(self._sync.health, **kwargs)


def create_client(
    base_url: str,
    api_key: str,
    **kwargs: Any,
) -> HeimdallClient:
    """Create a synchronous Heimdall client."""
    return HeimdallClient(base_url, api_key, **kwargs)


def create_async_client(
    base_url: str,
    api_key: str,
    **kwargs: Any,
) -> AsyncHeimdallClient:
    """Create an asynchronous Heimdall client."""
    return AsyncHeimdallClient(base_url, api_key, **kwargs)
