"""Loaded by every server process the harness starts (it is on PYTHONPATH).

Every outgoing HTTP call to another computer goes to the stand-in instead, with the real host in
`x-standin-host`. Any other attempt to look up another computer fails. So nothing leaves.
"""

import os

import httpx
from guard import block_other_hosts

_PORT = int(os.environ["STANDIN_PORT"])
# Hosts whose connections are refused: sent to a port nothing listens on.
_CLOSED = set(os.environ.get("STANDIN_CLOSED", "").split(",")) - {""}
_LOCAL = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "::", ""}

_send = httpx.AsyncHTTPTransport.handle_async_request


async def _redirected(self, request):
    host = request.url.host
    if host not in _LOCAL:
        request.headers["x-standin-host"] = host
        request.headers["host"] = f"127.0.0.1:{_PORT}"
        request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=1 if host in _CLOSED else _PORT)
    return await _send(self, request)


httpx.AsyncHTTPTransport.handle_async_request = _redirected
block_other_hosts(os.environ.get("STANDIN_DB_HOST", ""))
