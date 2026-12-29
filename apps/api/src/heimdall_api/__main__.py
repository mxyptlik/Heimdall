import socket
import sys
from contextlib import suppress

import uvicorn

from .app import create_app
from .config import ConfigError, load_settings
from .log_setup import configure_logging


def main() -> None:
    configure_logging()
    try:
        settings = load_settings()
    except ConfigError as exc:
        sys.exit(f"configuration error: {exc}")
    if settings.workers > 1:
        uvicorn.run(
            "heimdall_api.app:from_environment",
            factory=True,
            workers=settings.workers,
            host=settings.host,
            port=settings.port,
            log_config=None,
            timeout_graceful_shutdown=60,
        )
        return
    config = uvicorn.Config(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_config=None,
        timeout_graceful_shutdown=60,
    )
    server = uvicorn.Server(config)
    # "::" must take IPv4 too, which asyncio's own listening socket would not.
    sockets = None
    if settings.host == "::" and socket.has_dualstack_ipv6():
        sockets = [
            socket.create_server(
                ("::", settings.port), family=socket.AF_INET6, dualstack_ipv6=True, backlog=2048
            )
        ]
    with suppress(KeyboardInterrupt):
        server.run(sockets=sockets)
    if not server.started:
        sys.exit(3)


if __name__ == "__main__":
    main()
