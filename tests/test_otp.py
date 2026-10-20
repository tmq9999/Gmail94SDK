from __future__ import annotations

import httpx
import pytest
import respx

from gmail94.client import Gmail94Client
from gmail94.exceptions import (
    Gmail94APIError,
    Gmail94ConnectionError,
    Gmail94ResponseError,
    Gmail94ValidationError,
)
from gmail94.models import OTPOrder, OTPResult

BASE_URL = "https://gmail94.com/api"
TOKEN = "secret-token"


@pytest.mark.asyncio
@respx.mock
async def test_create_order_parses_documented_response() -> None:
    route = respx.get(f"{BASE_URL}/otp/create").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "email": "user@gmail.com",
                    "order_id": "68bdb654d878a",
                },
            },
        )
    )

    async with Gmail94Client(token=TOKEN) as client:
        order = await client.create_otp_order(service="facebook")

    assert order == OTPOrder(email="user@gmail.com", order_id="68bdb654d878a")
    assert dict(route.calls[0].request.url.params) == {
        "service": "facebook",
        "token": TOKEN,
    }


@pytest.mark.asyncio
@respx.mock
async def test_create_order_is_never_retried_after_http_failure() -> None:
    route = respx.get(f"{BASE_URL}/otp/create").mock(
        return_value=httpx.Response(
            500,
            json={"success": False, "message": "Internal server error"},
        )
    )

    async with Gmail94Client(token=TOKEN) as client:
        with pytest.raises(Gmail94APIError):
            await client.create_otp_order(service="facebook")

    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_create_order_is_never_retried_after_connection_failure() -> None:
    route = respx.get(f"{BASE_URL}/otp/create").mock(side_effect=httpx.ConnectError("offline"))

    async with Gmail94Client(token=TOKEN) as client:
        with pytest.raises(Gmail94ConnectionError, match="offline"):
            await client.create_otp_order(service="facebook")

    assert route.call_count == 1


@pytest.mark.asyncio
@respx.mock
async def test_read_otp_preserves_leading_zero() -> None:
    respx.get(f"{BASE_URL}/otp/read").mock(
        return_value=httpx.Response(200, json={"success": True, "otp": "03909"})
    )

    async with Gmail94Client(token=TOKEN) as client:
        result = await client.read_otp(order_id="order-1", service="facebook")

    assert result == OTPResult(otp="03909")
    assert result.otps == []
    assert result.is_new is None


@pytest.mark.asyncio
@respx.mock
async def test_read_otp_exposes_live_newness_metadata() -> None:
    respx.get(f"{BASE_URL}/otp/read").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "otp": "052678",
                "otps": ["052678", "03909"],
                "is_new": False,
            },
        )
    )

    async with Gmail94Client(token=TOKEN) as client:
        result = await client.read_otp(order_id="order-1", service="chatgpt")

    assert result.otp == "052678"
    assert result.otps == ["052678", "03909"]
    assert result.is_new is False


@pytest.mark.asyncio
@respx.mock
async def test_read_otp_raises_on_404() -> None:
    respx.get(f"{BASE_URL}/otp/read").mock(
        return_value=httpx.Response(
            404,
            json={"success": False, "message": "Resource not found"},
        )
    )

    async with Gmail94Client(token=TOKEN) as client:
        with pytest.raises(Gmail94APIError, match="Resource not found") as raised:
            await client.read_otp(order_id="missing", service="facebook")

    assert raised.value.status_code == 404


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("method", "kwargs"),
    [
        ("create_otp_order", {"service": " "}),
        ("read_otp", {"order_id": " ", "service": "facebook"}),
        ("read_otp", {"order_id": "order-1", "service": " "}),
    ],
)
async def test_otp_methods_reject_blank_identifiers_before_request(
    method: str,
    kwargs: dict[str, str],
) -> None:
    async with Gmail94Client(token=TOKEN) as client:
        with pytest.raises(Gmail94ValidationError):
            await getattr(client, method)(**kwargs)


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "data",
    [None, [], {}, {"email": "user@gmail.com"}, {"order_id": "order-1"}],
)
async def test_malformed_order_data_becomes_response_error(data: object) -> None:
    respx.get(f"{BASE_URL}/otp/create").mock(
        return_value=httpx.Response(200, json={"success": True, "data": data})
    )

    async with Gmail94Client(token=TOKEN) as client:
        with pytest.raises(Gmail94ResponseError, match="otp/create"):
            await client.create_otp_order(service="facebook")


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    "payload",
    [{"success": True}, {"success": True, "otp": 3909}, {"success": True, "otp": " "}],
)
async def test_malformed_otp_becomes_response_error(payload: dict[str, object]) -> None:
    respx.get(f"{BASE_URL}/otp/read").mock(return_value=httpx.Response(200, json=payload))

    async with Gmail94Client(token=TOKEN) as client:
        with pytest.raises(Gmail94ResponseError, match="otp/read"):
            await client.read_otp(order_id="order-1", service="facebook")

