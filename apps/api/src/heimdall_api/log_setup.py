"""Logging set-up, the same in the server process and in every worker process."""

import logging


def _without_query(record: logging.LogRecord) -> bool:
    """A sign-in address carries a one-use code, which does not belong in a log."""
    if isinstance(record.args, tuple) and len(record.args) == 5:
        client, method, path, *rest = record.args
        record.args = (client, method, str(path).split("?")[0], *rest)
    return True


def configure_logging() -> None:
    """Set up logging once for this process, and hide one-use codes from access logs."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    access = logging.getLogger("uvicorn.access")
    if _without_query not in access.filters:
        access.addFilter(_without_query)
