from __future__ import annotations

import logging
import re
from asyncio import sleep
from collections.abc import Mapping
from typing import Any, TypeAlias
from urllib.parse import quote

import httpx

from .config import RetryConfig
from .exceptions import Gmail94APIError, Gmail94ConnectionError, Gmail94ResponseError

QueryValue: TypeAlias = str | int | float | bool | None
QueryParams: TypeAlias = Mapping[str, QueryValue]

logger = logging.getLogger(__name__)

_SENSITIVE_KEYS = {"api_key", "authorization", "password", "token"}
_SENSITIVE_QUERY_PATTERN = re.compile(
    r"(?i)([?&](?:api_key|authorization|password|token)=)[^&#\s\"']*"
)


def _redact_sensitive_query_values(value: str) -> str:
    return _SENSITIVE_QUERY_PATTERN.sub(r"\1[REDACTED]", value)


def _redact_string(value: str, token: str) -> str:
    redacted = value
    if token:
        redacted = redacted.replace(token, "[REDACTED]")
        redacted = redacted.replace(quote(token, safe=""), "[REDACTED]")
    return _redact_sensitive_query_values(redacted)


def _redact(value: Any, token: str) -> Any:
    if isinstance(value, Mapping):
        redacted: dict[Any, Any] = {}
        for key, item in value.items():
            safe_key = _redact_string(key, token) if isinstance(key, str) else key
            redacted[safe_key] = (
                "[REDACTED]"
                if str(key).lower() in _SENSITIVE_KEYS
                else _redact(item, token)
            )
        return redacted
    if isinstance(value, list):
        return [_redact(item, token) for item in value]
    if isinstance(value, tuple):
        return tuple(_redact(item, token) for item in value)
    if isinstance(value, str):
        return _redact_string(value, token)
    return value


class _SensitiveQueryFilter(logging.Filter):
    """Redact sensitive query values from HTTPX's built-in request log."""

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = _redact_sensitive_query_values(str(record.msg))
        if isinstance(record.args, tuple):
            record.args = tuple(self._redact_argument(item) for item in record.args)
        elif isinstance(record.args, Mapping):
            record.args = {
                key: self._redact_argument(item) for key, item in record.args.items()
            }
        return True

    @staticmethod
    def _redact_argument(value: object) -> object:
        if isinstance(value, (str, httpx.URL)):
            return _redact_sensitive_query_values(str(value))
        return value


_httpx_logger = logging.getLogger("httpx")
if not any(isinstance(item, _SensitiveQueryFilter) for item in _httpx_logger.filters):
    _httpx_logger.addFilter(_SensitiveQueryFilter())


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
            connection_error: Gmail94ConnectionError | None = None
            response: httpx.Response | None = None
            try:
                response = await self._http_client.request(method, url, params=request_params)
            except httpx.RequestError as exc:
                if attempt < attempts:
                    await self._backoff(attempt)
                    continue
                connection_error = Gmail94ConnectionError(
                    _redact_string(str(exc), self._token)
                )

            if connection_error is not None:
                raise connection_error
            if response is None:
                raise RuntimeError("request completed without a response")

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
        invalid_json = False
        try:
            payload = response.json()
        except ValueError:
            invalid_json = True
            payload = None

        is_success_status = 200 <= response.status_code < 300
        if invalid_json:
            if not is_success_status:
                raise Gmail94APIError(
                    f"Gmail94 returned HTTP {response.status_code}",
                    status_code=response.status_code,
                )
            raise Gmail94ResponseError("Gmail94 returned invalid JSON")

        if not isinstance(payload, Mapping):
            if not is_success_status:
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
        success_flag = payload.get("success")
        status_flag = payload.get("status")
        if (
            isinstance(success_flag, bool)
            and isinstance(status_flag, bool)
            and success_flag != status_flag
        ):
            raise Gmail94ResponseError("Gmail94 response has contradictory success flags")

        explicit_failure = payload.get("success") is False or payload.get("status") is False
        if not is_success_status or explicit_failure:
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

