"""Loaded by every server process the harness starts (it is on PYTHONPATH).

Every outgoing HTTP call to another computer goes to the stand-in instead, with the real host in
`x-standin-host`. Any other attempt to look up another computer fails. So nothing leaves.
"""

import os
import socket

import httpx

_PORT = int(os.environ["STANDIN_PORT"])
_LOCAL = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "::", ""}
_ALLOWED = _LOCAL | {os.environ.get("STANDIN_DB_HOST", "")}

_send = httpx.AsyncHTTPTransport.handle_async_request
_lookup = socket.getaddrinfo


async def _redirected(self, request):
    host = request.url.host
    if host not in _LOCAL:
        request.headers["x-standin-host"] = host
        request.headers["host"] = f"127.0.0.1:{_PORT}"
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=_PORT)
    return await _send(self, request)


def _guarded(host, *args, **kwargs):
    name = host.decode() if isinstance(host, bytes) else host
    if name is not None and name not in _ALLOWED:
        raise socket.gaierror(f"blocked by the test harness: {name}")
    return _lookup(host, *args, **kwargs)


httpx.AsyncHTTPTransport.handle_async_request = _redirected
socket.getaddrinfo = _guarded
