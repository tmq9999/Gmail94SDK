from __future__ import annotations

from typing import Any


class Gmail94Error(Exception):
    """Base exception for all Gmail94 SDK failures."""


class Gmail94ValidationError(Gmail94Error, ValueError):
    """Raised when local input or configuration is invalid."""


class Gmail94ConnectionError(Gmail94Error):
    """Raised when Gmail94 cannot be reached after allowed retries."""


class Gmail94ResponseError(Gmail94Error):
    """Raised when Gmail94 returns malformed or unexpected data."""


class Gmail94APIError(Gmail94Error):
    """Raised when Gmail94 returns an HTTP or payload-level failure."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        payload: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload


class Gmail94OTPTimeoutError(Gmail94Error):
    """Raised when an OTP is not available before the polling deadline."""

    def __init__(self, order_id: str, timeout: float) -> None:
        super().__init__(f"OTP for order {order_id!r} was not available within {timeout:g} seconds")
        self.order_id = order_id
        self.timeout = timeout

