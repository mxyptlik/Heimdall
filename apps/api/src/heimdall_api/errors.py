from typing import Literal

Billed = Literal["no", "maybe"]


class ApiError(Exception):
    """An error the caller sees, always saying whether the call may have been billed."""

    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        *,
        billed: Billed = "no",
        retry_after: int | None = None,
    ) -> None:
        # It may quote the caller, and half a character cannot be sent.
        message = message.encode("utf-8", "replace").decode()
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.billed = billed
        self.retry_after = retry_after


def invalid(message: str) -> ApiError:
    return ApiError(400, "INVALID_REQUEST", message)
