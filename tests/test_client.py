from __future__ import annotations

import traceback
from decimal import Decimal

import httpx
import pytest
import respx

from gmail94.client import Gmail94Client
from gmail94.config import PollingConfig, RetryConfig
from gmail94.exceptions import Gmail94ResponseError, Gmail94ValidationError

BASE_URL = "https://gmail94.com/api"
TOKEN = "secret-token"


@pytest.mark.asyncio
@respx.mock
async def test_get_profile_is_authenticated_but_services_are_public() -> None:
    profile_route = respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "name": "khainv",
                    "email": "google@gmail.com",
                    "money": "969500",
                },
            },
        )
    )
    services_route = respx.get(f"{BASE_URL}/services").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": True,
                "message": "Services fetched successfully",
                "data": [
                    {
                        "id": 3,
                        "name": "facebook",
                        "slug": "facebook",
                        "price": "1000",
                        "description": None,
                    }
                ],
            },
        )
    )

    async with Gmail94Client(token=TOKEN) as client:
        profile = await client.get_profile()
        services = await client.list_services()

    assert profile.money == Decimal("969500")
    assert services[0].slug == "facebook"
    assert profile_route.calls[0].request.url.params["token"] == TOKEN
    assert "token" not in services_route.calls[0].request.url.params


@pytest.mark.asyncio
async def test_client_closes_only_an_owned_http_client() -> None:
    async with Gmail94Client(token=TOKEN) as owned:
        owned_http = owned.http_client
    assert owned_http.is_closed

    async with httpx.AsyncClient() as external:
        async with Gmail94Client(token=TOKEN, http_client=external):
            pass
        assert not external.is_closed


def test_client_exposes_normalized_configuration() -> None:
    retry = RetryConfig(max_attempts=2, backoff_seconds=0.25)
    polling = PollingConfig(timeout=60.0, interval=2.0)
    client = Gmail94Client(
        token=TOKEN,
        base_url=f"{BASE_URL}/",
        retry=retry,
        polling=polling,
    )

    assert client.base_url == BASE_URL
    assert client.retry is retry
    assert client.polling is polling
    assert client.transport is not None


@pytest.mark.parametrize(
    ("keyword", "value"),
    [("token", ""), ("token", "   "), ("base_url", ""), ("base_url", "   ")],
)
def test_client_rejects_blank_token_or_base_url(keyword: str, value: str) -> None:
    kwargs = {"token": TOKEN, keyword: value}
    with pytest.raises(Gmail94ValidationError):
        Gmail94Client(**kwargs)


@pytest.mark.asyncio
@respx.mock
@pytest.mark.parametrize(
    ("method_name", "path", "payload"),
    [
        ("get_profile", "profile", {"success": True}),
        ("get_profile", "profile", {"success": True, "data": []}),
        ("get_profile", "profile", {"success": True, "data": {"money": "bad"}}),
        ("list_services", "services", {"status": True, "data": {}}),
    ],
)
async def test_endpoint_shape_errors_become_response_errors(
    method_name: str,
    path: str,
    payload: dict[str, object],
) -> None:
    respx.get(f"{BASE_URL}/{path}").mock(return_value=httpx.Response(200, json=payload))
    async with Gmail94Client(token=TOKEN) as client:
        method = getattr(client, method_name)
        with pytest.raises(Gmail94ResponseError, match=path):
            await method()


@pytest.mark.asyncio
@respx.mock
async def test_extra_profile_fields_survive_model_parsing() -> None:
    respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "name": "khainv",
                    "email": "google@gmail.com",
                    "money": "1",
                    "account_tier": "internal",
                },
            },
        )
    )

    async with Gmail94Client(token=TOKEN) as client:
        profile = await client.get_profile()

    assert profile.model_extra == {"account_tier": "internal"}


@pytest.mark.asyncio
@respx.mock
async def test_model_validation_error_does_not_retain_secret_context() -> None:
    respx.get(f"{BASE_URL}/profile").mock(
        return_value=httpx.Response(
            200,
            json={
                "success": True,
                "data": {
                    "name": "khainv",
                    "email": "google@gmail.com",
                    "money": f"invalid-{TOKEN}",
                },
            },
        )
    )

    async with Gmail94Client(token=TOKEN) as client:
        with pytest.raises(Gmail94ResponseError) as raised:
            await client.get_profile()

    rendered = "".join(traceback.format_exception(raised.value))
    assert TOKEN not in rendered
    assert raised.value.__cause__ is None
    assert raised.value.__context__ is None

