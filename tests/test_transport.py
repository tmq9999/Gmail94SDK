from __future__ import annotations

import logging
import traceback
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock, call
from urllib.parse import quote

import httpx
import pytest
import respx

from gmail94.config import RetryConfig
from gmail94.exceptions import (
    Gmail94APIError,
    Gmail94ConnectionError,
    Gmail94ResponseError,
)
from gmail94.transport import Transport

BASE_URL = "https://gmail94.com/api"
TOKEN = "secret-token"


@pytest.fixture
async def http_client() -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient() as client:
        yield client


def make_transport(
    client: httpx.AsyncClient,
    *,
    retry: RetryConfig | None = None,
) -> Transport:
    return Transport(BASE_URL, TOKEN, client, retry or RetryConfig())


@pytest.mark.asyncio
@respx.mock
async def test_authenticated_request_injects_token(http_client: httpx.AsyncClient) -> None:
    route = respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(200, json={"success": True, "data": {}})
    )

    payload = await make_transport(http_client).request_json("GET", "profile", idempotent=True)

    assert payload["success"] is True
    assert route.calls[0].request.url.params["token"] == TOKEN


@pytest.mark.asyncio
@respx.mock
async def test_public_request_omits_token_and_does_not_mutate_params(
    http_client: httpx.AsyncClient,
) -> None:
    route = respx.get(f"{BASE_URL}/services").mock(
        return_value=httpx.Response(200, json={"status": True, "data": []})
    )
    params = {"page": 1}

    await make_transport(http_client).request_json(
        "GET", "/services", params=params, authenticated=False, idempotent=True
    )

    assert dict(route.calls[0].request.url.params) == {"page": "1"}
    assert params == {"page": 1}


@pytest.mark.asyncio
@respx.mock
async def test_idempotent_request_retries_5xx_then_succeeds(
    http_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    success_payload = {"success": True, "data": {}}
    route = respx.get(f"{BASE_URL}/profile").mock(
        side_effect=[
            httpx.Response(500, json={"success": False, "message": "temporary"}),
            httpx.Response(502, json={"success": False, "message": "temporary"}),
            httpx.Response(200, json=success_payload),
        ]
    )
    sleep = AsyncMock()
    monkeypatch.setattr("gmail94.transport.sleep", sleep)

    payload = await make_transport(http_client).request_json("GET", "profile", idempotent=True)

    assert payload == success_payload
    assert route.call_count == 3
    assert sleep.await_args_list == [call(0.5), call(1.0)]


@pytest.mark.asyncio
@respx.mock
async def test_network_failures_become_connection_error_after_retries(
    http_client: httpx.AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    route = respx.get(f"{BASE_URL}/profile").mock(side_effect=httpx.ConnectError("offline"))
    sleep = AsyncMock()
    monkeypatch.setattr("gmail94.transport.sleep", sleep)

    with pytest.raises(Gmail94ConnectionError, match="offline"):
        await make_transport(http_client).request_json("GET", "profile", idempotent=True)

    assert route.call_count == 3
    assert sleep.await_args_list == [call(0.5), call(1.0)]


@pytest.mark.asyncio
@respx.mock
async def test_non_idempotent_request_does_not_retry_5xx(
    http_client: httpx.AsyncClient,
) -> None:
    route = respx.get(f"{BASE_URL}/otp/create").mock(
        return_value=httpx.Response(500, json={"success": False, "message": "temporary"})
    )

    with pytest.raises(Gmail94APIError) as raised:
        await make_transport(http_client).request_json("GET", "otp/create")

    assert raised.value.status_code == 500
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("status_code", [400, 403])
async def test_client_errors_are_not_retried(
    http_client: httpx.AsyncClient,
    status_code: int,
) -> None:
    route = respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(
            status_code,
            json={"success": False, "message": "Unauthorized"},
        )
    )

    with pytest.raises(Gmail94APIError) as raised:
        await make_transport(http_client).request_json("GET", "profile", idempotent=True)

    assert raised.value.status_code == status_code
    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_invalid_success_json_becomes_response_error(
    http_client: httpx.AsyncClient,
) -> None:
    respx.get(f"{BASE_URL}/profile").mock(return_value=httpx.Response(200, text="not-json"))

    with pytest.raises(Gmail94ResponseError, match="invalid JSON"):
        await make_transport(http_client).request_json("GET", "profile")


@pytest.mark.asyncio
@respx.mock
async def test_non_mapping_success_json_becomes_response_error(
    http_client: httpx.AsyncClient,
) -> None:
    respx.get(f"{BASE_URL}/profile").mock(return_value=httpx.Response(200, json=[]))

    with pytest.raises(Gmail94ResponseError, match="JSON object"):
        await make_transport(http_client).request_json("GET", "profile")


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("flag", ["success", "status"])
async def test_explicit_false_success_flags_become_api_errors(
    http_client: httpx.AsyncClient,
    flag: str,
) -> None:
    respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(200, json={flag: False, "message": "Rejected"})
    )

    with pytest.raises(Gmail94APIError, match="Rejected") as raised:
        await make_transport(http_client).request_json("GET", "profile")

    assert raised.value.status_code == 200


@pytest.mark.asyncio
@respx.mock
async def test_api_errors_and_logs_redact_token_everywhere(
    http_client: httpx.AsyncClient,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="gmail94.transport")
    respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(
            403,
            json={
                "success": False,
                "message": f"bad credential {TOKEN}",
                "data": {
                    "token": TOKEN,
                    TOKEN: "echoed key",
                    "detail": f"received={TOKEN}",
                },
            },
        )
    )

    with pytest.raises(Gmail94APIError) as raised:
        await make_transport(http_client).request_json("GET", "profile", idempotent=True)

    rendered = f"{raised.value} {raised.value.payload} {caplog.text}"
    assert TOKEN not in rendered
    assert "[REDACTED]" in rendered


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize("status_code", [200, 403])
async def test_httpx_info_logs_redact_encoded_token_on_success_and_failure(
    http_client: httpx.AsyncClient,
    caplog: pytest.LogCaptureFixture,
    status_code: int,
) -> None:
    token = "a/b?c"
    caplog.set_level(logging.INFO)
    respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(
            status_code,
            json={"success": status_code == 200, "data": {}},
        )
    )

    request = Transport(BASE_URL, token, http_client, RetryConfig(max_attempts=1)).request_json(
        "GET", "profile", idempotent=True
    )
    if status_code == 200:
        await request
    else:
        with pytest.raises(Gmail94APIError):
            await request

    assert token not in caplog.text
    assert quote(token, safe="") not in caplog.text
    assert "[REDACTED]" in caplog.text


@pytest.mark.asyncio
@respx.mock
async def test_connection_error_does_not_retain_secret_exception_context(
    http_client: httpx.AsyncClient,
) -> None:
    respx.get(f"{BASE_URL}/profile").mock(
        side_effect=httpx.ConnectError(f"offline {BASE_URL}/profile?token={TOKEN}")
    )

    with pytest.raises(Gmail94ConnectionError) as raised:
        await Transport(
            BASE_URL,
            TOKEN,
            http_client,
            RetryConfig(max_attempts=1),
        ).request_json("GET", "profile", idempotent=True)

    rendered = "".join(traceback.format_exception(raised.value))
    assert TOKEN not in rendered
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


@pytest.mark.asyncio
@respx.mock
async def test_invalid_json_does_not_retain_secret_exception_context(
    http_client: httpx.AsyncClient,
) -> None:
    respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(200, text=f"not-json-{TOKEN}")
    )

    with pytest.raises(Gmail94ResponseError) as raised:
        await make_transport(http_client).request_json("GET", "profile")

    rendered = "".join(traceback.format_exception(raised.value))
    assert TOKEN not in rendered
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None


@pytest.mark.asyncio
@respx.mock
async def test_redirect_status_is_an_api_error(http_client: httpx.AsyncClient) -> None:
    respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(302, json={"success": True, "data": {}})
    )

    with pytest.raises(Gmail94APIError) as raised:
        await make_transport(http_client).request_json("GET", "profile")

    assert raised.value.status_code == 302


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "payload",
    [
        {"success": True, "status": False},
        {"success": False, "status": True},
    ],
)
async def test_contradictory_success_flags_are_response_errors(
    http_client: httpx.AsyncClient,
    payload: dict[str, bool],
) -> None:
    respx.get(f"{BASE_URL}/profile").mock(return_value=httpx.Response(200, json=payload))

    with pytest.raises(Gmail94ResponseError, match="contradictory"):
        await make_transport(http_client).request_json("GET", "profile")

