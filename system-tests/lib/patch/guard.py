"""Keep a test process on this computer: no real keys, no other hosts.

Used by the harness itself and, through sitecustomize.py, by every server it starts.
"""

import os
import re
import socket

_SECRET = re.compile(
    r"API_KEY|APIKEY|_KEY$|TOKEN|SECRET|PASSWORD|CREDENTIAL|SMTP|MAIL|_PROXY$"
    r"|^HEIMDALL_|^(AWS|AZURE|GOOGLE|OPENAI|ANTHROPIC|OPENROUTER|OPENCODE|VERCEL)_",
    re.IGNORECASE,
)


def scrub_environment() -> None:
    """Remove every credential and server setting, so no child process can inherit one."""
    for name in list(os.environ):
        if _SECRET.search(name):
            del os.environ[name]


def block_other_hosts(database_host: str) -> None:
    """Refuse to look up or connect to any other computer. The database host is allowed."""
    names = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "::", ""}
    lookup = socket.getaddrinfo
    connect, connect_ex = socket.socket.connect, socket.socket.connect_ex
    addresses: set[str] = set()
    if database_host:
        names.add(database_host)
        addresses = {found[4][0] for found in lookup(database_host, None)}

    def check(address):
        if isinstance(address, tuple):
            host = address[0]
            if not (host in names or host in addresses or host.startswith("127.")):
                raise OSError(f"blocked by the test harness: {host}")

    def guarded_lookup(host, *args, **kwargs):
        name = host.decode() if isinstance(host, bytes) else host
        if name is not None and name not in names | addresses and not name.startswith("127."):
            raise socket.gaierror(f"blocked by the test harness: {name}")
        return lookup(host, *args, **kwargs)

    def guarded_connect(self, address):
        check(address)
        return connect(self, address)

    def guarded_connect_ex(self, address):
        check(address)
        return connect_ex(self, address)

    socket.getaddrinfo = guarded_lookup
    socket.socket.connect = guarded_connect
    socket.socket.connect_ex = guarded_connect_ex
