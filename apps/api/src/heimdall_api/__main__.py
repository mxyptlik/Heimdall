import sys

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
    uvicorn.run(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_config=None,
        timeout_graceful_shutdown=60,
    )


if __name__ == "__main__":
    main()
