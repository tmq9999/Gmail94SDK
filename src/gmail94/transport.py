from __future__ import annotations

import logging
from asyncio import sleep
from collections.abc import Mapping
from typing import Any, TypeAlias

import httpx

from .config import RetryConfig
from .exceptions import Gmail94APIError, Gmail94ConnectionError, Gmail94ResponseError

QueryValue: TypeAlias = str | int | float | bool | None
QueryParams: TypeAlias = Mapping[str, QueryValue]

logger = logging.getLogger(__name__)

_SENSITIVE_KEYS = {"api_key", "authorization", "password", "token"}


def _redact_string(value: str, token: str) -> str:
    return value.replace(token, "[REDACTED]") if token else value


def _redact(value: Any, token: str) -> Any:
    if isinstance(value, Mapping):
        return {
            key: "[REDACTED]"
            if str(key).lower() in _SENSITIVE_KEYS
            else _redact(item, token)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [_redact(item, token) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact(item, token) for item in value)
    if isinstance(value, str):
        return _redact_string(value, token)
    return value


class Transport:
    """Execute Gmail94 requests with safe retries and diagnostics."""

    def __init__(
        self,
        base_url: str,
        token: str,
        http_client: httpx.AsyncClient,
        retry: RetryConfig,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._token = token
        self._http_client = http_client
        self._retry = retry

    async def request_json(
        self,
        method: str,
        path: str,
        *,
        params: QueryParams | None = None,
        authenticated: bool = True,
        idempotent: bool = False,
    ) -> dict[str, Any]:
        normalized_path = path.lstrip("/")
        url = f"{self._base_url}/{normalized_path}"
        request_params: dict[str, QueryValue] = dict(params or {})
        if authenticated:
            request_params["token"] = self._token

        attempts = self._retry.max_attempts if idempotent else 1
        for attempt in range(1, attempts + 1):
            logger.debug(
                "Gmail94 request method=%s path=%s params=%r",
                method.upper(),
                normalized_path,
                _redact(request_params, self._token),
            )
            try:
                response = await self._http_client.request(method, url, params=request_params)
            except httpx.RequestError as exc:
                if attempt < attempts:
                    await self._backoff(attempt)
                    continue
                raise Gmail94ConnectionError(_redact_string(str(exc), self._token)) from exc

            if response.status_code >= 500 and attempt < attempts:
                await self._backoff(attempt)
                continue

            return self._parse_response(response)

        raise RuntimeError("unreachable retry state")

    async def _backoff(self, attempt: int) -> None:
        delay = self._retry.backoff_seconds * attempt
        if delay:
            await sleep(delay)

    def _parse_response(self, response: httpx.Response) -> dict[str, Any]:
        try:
            payload = response.json()
        except ValueError as exc:
            if response.is_error:
                raise Gmail94APIError(
                    f"Gmail94 returned HTTP {response.status_code}",
                    status_code=response.status_code,
                ) from exc
            raise Gmail94ResponseError("Gmail94 returned invalid JSON") from exc

        if not isinstance(payload, Mapping):
            if response.is_error:
                raise Gmail94APIError(
                    f"Gmail94 returned HTTP {response.status_code}",
                    status_code=response.status_code,
                    payload=_redact(payload, self._token),
                )
            raise Gmail94ResponseError("Gmail94 response must be a JSON object")

        safe_payload = _redact(payload, self._token)
        raw_message = payload.get("message")
        message = (
            _redact_string(raw_message, self._token)
            if isinstance(raw_message, str)
            else f"Gmail94 returned HTTP {response.status_code}"
        )
        explicit_failure = payload.get("success") is False or payload.get("status") is False
        if response.is_error or explicit_failure:
            logger.warning(
                "Gmail94 API error status=%s message=%s payload=%r",
                response.status_code,
                message,
                safe_payload,
            )
            raise Gmail94APIError(
                message,
                status_code=response.status_code,
                payload=safe_payload,
            )

        return dict(payload)

