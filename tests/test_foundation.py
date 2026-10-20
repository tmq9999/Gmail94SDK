from __future__ import annotations

from decimal import Decimal
from math import inf, nan
from typing import Any

import pytest
from pydantic import ValidationError

from gmail94.config import PollingConfig, RetryConfig
from gmail94.exceptions import (
    Gmail94APIError,
    Gmail94OTPTimeoutError,
    Gmail94ValidationError,
)
from gmail94.models import OTPOrder, OTPResult, Profile, Service


def test_config_defaults() -> None:
    assert RetryConfig() == RetryConfig(max_attempts=3, backoff_seconds=0.5)
    assert PollingConfig() == PollingConfig(timeout=120.0, interval=3.0)


@pytest.mark.parametrize("max_attempts", [0, -1, True, 1.5])
def test_retry_config_rejects_invalid_attempts(max_attempts: Any) -> None:
    with pytest.raises(Gmail94ValidationError):
        RetryConfig(max_attempts=max_attempts)


@pytest.mark.parametrize("backoff", [-0.1, inf, nan])
def test_retry_config_rejects_invalid_backoff(backoff: float) -> None:
    with pytest.raises(Gmail94ValidationError):
        RetryConfig(backoff_seconds=backoff)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("timeout", 0.0),
        ("timeout", -1.0),
        ("timeout", inf),
        ("timeout", nan),
        ("interval", 0.0),
        ("interval", -1.0),
        ("interval", inf),
        ("interval", nan),
    ],
)
def test_polling_config_rejects_non_positive_or_non_finite_values(
    field: str,
    value: float,
) -> None:
    kwargs = {field: value}
    with pytest.raises(Gmail94ValidationError):
        PollingConfig(**kwargs)


def test_response_models_preserve_money_and_otp_types() -> None:
    assert Profile(name="n", email="e", money="969500").money == Decimal("969500")
    assert Service(id=3, name="facebook", slug="facebook", price="1000").price == Decimal(
        "1000"
    )
    assert OTPResult(otp="03909").otp == "03909"


def test_response_models_allow_extra_fields() -> None:
    profile = Profile(name="n", email="e", money="1", future_field=True)
    assert profile.model_extra == {"future_field": True}


@pytest.mark.parametrize(
    ("model", "values"),
    [
        (Profile, {"name": " ", "email": "e", "money": "1"}),
        (Profile, {"name": "n", "email": " ", "money": "1"}),
        (Service, {"id": 1, "name": "n", "slug": " ", "price": "1"}),
        (OTPOrder, {"email": " ", "order_id": "order"}),
        (OTPOrder, {"email": "e", "order_id": " "}),
        (OTPResult, {"otp": " "}),
    ],
)
def test_response_models_reject_blank_documented_strings(
    model: type[Profile] | type[Service] | type[OTPOrder] | type[OTPResult],
    values: dict[str, object],
) -> None:
    with pytest.raises(ValidationError):
        model.model_validate(values)


def test_api_error_retains_safe_context() -> None:
    error = Gmail94APIError("Unauthorized", status_code=403, payload={"success": False})
    assert error.status_code == 403
    assert error.payload == {"success": False}


def test_otp_timeout_error_retains_order_and_timeout() -> None:
    error = Gmail94OTPTimeoutError("order-1", 120.0)
    assert error.order_id == "order-1"
    assert error.timeout == 120.0

