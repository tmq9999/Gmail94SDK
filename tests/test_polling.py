from __future__ import annotations

from asyncio import CancelledError
from asyncio import sleep as real_sleep
from math import inf, nan
from unittest.mock import AsyncMock, call

import pytest

import gmail94.client as client_module
from gmail94.client import Gmail94Client
from gmail94.config import PollingConfig
from gmail94.exceptions import (
    Gmail94APIError,
    Gmail94OTPTimeoutError,
    Gmail94ResponseError,
    Gmail94ValidationError,
)
from gmail94.models import OTPResult

TOKEN = "secret-token"


class FakeLoop:
    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now


@pytest.mark.asyncio
async def test_wait_for_otp_retries_404_then_returns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with Gmail94Client(token=TOKEN) as client:
        read_otp = AsyncMock(
            side_effect=[
                Gmail94APIError("Resource not found", status_code=404),
                OTPResult(otp="03909"),
            ]
        )
        client.read_otp = read_otp
        sleep = AsyncMock()
        monkeypatch.setattr(client_module, "sleep", sleep)

        result = await client.wait_for_otp(order_id="order-1", service="facebook")

    assert result.otp == "03909"
    sleep.assert_awaited_once_with(3.0)
    assert read_otp.await_count == 2


@pytest.mark.asyncio
async def test_wait_for_otp_times_out_at_deadline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeLoop()

    async def advance(delay: float) -> None:
        clock.now += delay

    fake_sleep = AsyncMock(side_effect=advance)
    monkeypatch.setattr(client_module, "get_running_loop", lambda: clock)
    monkeypatch.setattr(client_module, "sleep", fake_sleep)

    async with Gmail94Client(token=TOKEN) as client:
        read_otp = AsyncMock(
            side_effect=Gmail94APIError("Resource not found", status_code=404)
        )
        client.read_otp = read_otp

        with pytest.raises(Gmail94OTPTimeoutError) as raised:
            await client.wait_for_otp(
                order_id="order-1",
                service="facebook",
                timeout=5.0,
                poll_interval=3.0,
            )

    assert raised.value.order_id == "order-1"
    assert raised.value.timeout == 5.0
    assert fake_sleep.await_args_list == [call(3.0), call(2.0)]
    assert read_otp.await_count == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("status_code", [400, 403, 500])
async def test_wait_for_otp_propagates_non_404_api_errors_without_polling(
    monkeypatch: pytest.MonkeyPatch,
    status_code: int,
) -> None:
    sleep = AsyncMock()
    monkeypatch.setattr(client_module, "sleep", sleep)
    error = Gmail94APIError("failed", status_code=status_code)

    async with Gmail94Client(token=TOKEN) as client:
        read_otp = AsyncMock(side_effect=error)
        client.read_otp = read_otp
        with pytest.raises(Gmail94APIError) as raised:
            await client.wait_for_otp(order_id="order-1", service="facebook")

    assert raised.value is error
    assert read_otp.await_count == 1
    sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_wait_for_otp_propagates_response_error_without_polling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleep = AsyncMock()
    monkeypatch.setattr(client_module, "sleep", sleep)
    error = Gmail94ResponseError("malformed")

    async with Gmail94Client(token=TOKEN) as client:
        read_otp = AsyncMock(side_effect=error)
        client.read_otp = read_otp
        with pytest.raises(Gmail94ResponseError) as raised:
            await client.wait_for_otp(order_id="order-1", service="facebook")

    assert raised.value is error
    assert read_otp.await_count == 1
    sleep.assert_not_awaited()


@pytest.mark.asyncio
async def test_wait_for_otp_propagates_cancellation() -> None:
    async with Gmail94Client(token=TOKEN) as client:
        client.read_otp = AsyncMock(side_effect=CancelledError())
        with pytest.raises(CancelledError):
            await client.wait_for_otp(order_id="order-1", service="facebook")


@pytest.mark.asyncio
async def test_wait_for_otp_timeout_bounds_an_active_read() -> None:
    async def delayed_result(**_: str) -> OTPResult:
        await real_sleep(0.05)
        return OTPResult(otp="03909")

    async with Gmail94Client(token=TOKEN) as client:
        client.read_otp = AsyncMock(side_effect=delayed_result)
        with pytest.raises(Gmail94OTPTimeoutError) as raised:
            await client.wait_for_otp(
                order_id="order-1",
                service="facebook",
                timeout=0.01,
                poll_interval=0.01,
            )

    assert raised.value.order_id == "order-1"
    assert raised.value.timeout == 0.01


@pytest.mark.asyncio
async def test_wait_for_otp_per_call_interval_overrides_client_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleep = AsyncMock()
    monkeypatch.setattr(client_module, "sleep", sleep)

    async with Gmail94Client(
        token=TOKEN,
        polling=PollingConfig(timeout=60.0, interval=7.0),
    ) as client:
        client.read_otp = AsyncMock(
            side_effect=[
                Gmail94APIError("Resource not found", status_code=404),
                OTPResult(otp="12345"),
            ]
        )
        result = await client.wait_for_otp(
            order_id="order-1",
            service="facebook",
            timeout=10.0,
            poll_interval=1.0,
        )

    assert result.otp == "12345"
    sleep.assert_awaited_once_with(1.0)


@pytest.mark.asyncio
@pytest.mark.parametrize("field", ["timeout", "poll_interval"])
@pytest.mark.parametrize("value", [0.0, -1.0, inf, nan])
async def test_wait_for_otp_rejects_invalid_polling_values_before_read(
    field: str,
    value: float,
) -> None:
    async with Gmail94Client(token=TOKEN) as client:
        read_otp = AsyncMock()
        client.read_otp = read_otp
        kwargs = {field: value}
        with pytest.raises(Gmail94ValidationError):
            await client.wait_for_otp(order_id="order-1", service="facebook", **kwargs)
        read_otp.assert_not_awaited()

