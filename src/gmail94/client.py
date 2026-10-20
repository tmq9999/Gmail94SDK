from __future__ import annotations

from asyncio import get_running_loop, sleep
from asyncio import timeout as asyncio_timeout
from collections.abc import Mapping
from math import isfinite
from types import TracebackType
from typing import Any, Self, TypeVar

import httpx
from pydantic import BaseModel, TypeAdapter, ValidationError

from .config import PollingConfig, RetryConfig
from .exceptions import (
    Gmail94APIError,
    Gmail94OTPTimeoutError,
    Gmail94ResponseError,
    Gmail94ValidationError,
)
from .models import OTPOrder, OTPResult, Profile, Service
from .transport import Transport

DEFAULT_BASE_URL = "https://gmail94.com/api"
ModelT = TypeVar("ModelT", bound=BaseModel)


def _non_empty_string(value: object, name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Gmail94ValidationError(f"{name} must be a non-empty string")
    return value.strip()


def _positive_finite(value: object, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not isfinite(value)
        or value <= 0
    ):
        raise Gmail94ValidationError(f"{name} must be a positive finite number")
    return float(value)


class Gmail94Client:
    """Asynchronous entry point for the Gmail94 API."""

    def __init__(
        self,
        token: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float | httpx.Timeout = 30.0,
        retry: RetryConfig | None = None,
        polling: PollingConfig | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        resolved_token = _non_empty_string(token, "token")
        resolved_base_url = _non_empty_string(base_url, "base_url").rstrip("/")
        self._base_url = resolved_base_url
        self._retry = retry or RetryConfig()
        self._polling = polling or PollingConfig()
        self._owns_http_client = http_client is None
        self._http_client = http_client or httpx.AsyncClient(timeout=timeout)
        self._transport = Transport(
            self._base_url,
            resolved_token,
            self._http_client,
            self._retry,
        )

    @property
    def base_url(self) -> str:
        return self._base_url

    @property
    def http_client(self) -> httpx.AsyncClient:
        return self._http_client

    @property
    def retry(self) -> RetryConfig:
        return self._retry

    @property
    def polling(self) -> PollingConfig:
        return self._polling

    @property
    def transport(self) -> Transport:
        return self._transport

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_http_client and not self._http_client.is_closed:
            await self._http_client.aclose()

    async def get_profile(self) -> Profile:
        payload = await self._transport.request_json("GET", "profile", idempotent=True)
        data = payload.get("data")
        if not isinstance(data, Mapping):
            raise Gmail94ResponseError("Gmail94 profile response has invalid data")
        return self._validate_model(Profile, data, "profile")

    async def list_services(self) -> list[Service]:
        payload = await self._transport.request_json(
            "GET",
            "services",
            authenticated=False,
            idempotent=True,
        )
        data = payload.get("data")
        if not isinstance(data, list):
            raise Gmail94ResponseError("Gmail94 services response has invalid data")
        try:
            return TypeAdapter(list[Service]).validate_python(data)
        except ValidationError:
            pass
        raise Gmail94ResponseError("Gmail94 services response has invalid data")

    async def create_otp_order(self, *, service: str) -> OTPOrder:
        resolved_service = _non_empty_string(service, "service")
        payload = await self._transport.request_json(
            "GET",
            "otp/create",
            params={"service": resolved_service},
            idempotent=False,
        )
        data = payload.get("data")
        if not isinstance(data, Mapping):
            raise Gmail94ResponseError("Gmail94 otp/create response has invalid data")
        return self._validate_model(OTPOrder, data, "otp/create")

    async def read_otp(self, *, order_id: str, service: str) -> OTPResult:
        resolved_order_id = _non_empty_string(order_id, "order_id")
        resolved_service = _non_empty_string(service, "service")
        payload = await self._transport.request_json(
            "GET",
            "otp/read",
            params={"order_id": resolved_order_id, "service": resolved_service},
            idempotent=True,
        )
        return self._validate_model(
            OTPResult,
            {
                "otp": payload.get("otp"),
                "otps": payload.get("otps", []),
                "is_new": payload.get("is_new"),
            },
            "otp/read",
        )

    async def wait_for_otp(
        self,
        *,
        order_id: str,
        service: str,
        timeout: float | None = None,
        poll_interval: float | None = None,
    ) -> OTPResult:
        resolved_order_id = _non_empty_string(order_id, "order_id")
        resolved_service = _non_empty_string(service, "service")
        resolved_timeout = _positive_finite(
            self._polling.timeout if timeout is None else timeout,
            "timeout",
        )
        resolved_interval = _positive_finite(
            self._polling.interval if poll_interval is None else poll_interval,
            "poll_interval",
        )
        loop = get_running_loop()
        deadline = loop.time() + resolved_timeout
        deadline_context = asyncio_timeout(resolved_timeout)

        try:
            async with deadline_context:
                while True:
                    try:
                        return await self.read_otp(
                            order_id=resolved_order_id,
                            service=resolved_service,
                        )
                    except Gmail94APIError as exc:
                        if exc.status_code != 404:
                            raise

                    remaining = deadline - loop.time()
                    if remaining <= 0:
                        raise Gmail94OTPTimeoutError(resolved_order_id, resolved_timeout)
                    await sleep(min(resolved_interval, remaining))
                    if loop.time() >= deadline:
                        raise Gmail94OTPTimeoutError(resolved_order_id, resolved_timeout)
        except TimeoutError:
            if deadline_context.expired():
                raise Gmail94OTPTimeoutError(
                    resolved_order_id, resolved_timeout
                ) from None
            raise

    @staticmethod
    def _validate_model(model: type[ModelT], data: Any, endpoint: str) -> ModelT:
        try:
            return model.model_validate(data)
        except ValidationError:
            pass
        raise Gmail94ResponseError(f"Gmail94 {endpoint} response has invalid data")

