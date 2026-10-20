from __future__ import annotations

from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


def _strip_non_empty(value: str) -> str:
    stripped = value.strip()
    if not stripped:
        raise ValueError("value must not be empty")
    return stripped


class Gmail94ResponseModel(BaseModel):
    model_config = ConfigDict(extra="allow")


class Profile(Gmail94ResponseModel):
    name: str
    email: str
    money: Decimal

    _validate_name = field_validator("name")(_strip_non_empty)
    _validate_email = field_validator("email")(_strip_non_empty)


class Service(Gmail94ResponseModel):
    id: int
    name: str
    slug: str
    price: Decimal
    description: str | None = None

    _validate_name = field_validator("name")(_strip_non_empty)
    _validate_slug = field_validator("slug")(_strip_non_empty)


class OTPOrder(Gmail94ResponseModel):
    email: str
    order_id: str

    _validate_email = field_validator("email")(_strip_non_empty)
    _validate_order_id = field_validator("order_id")(_strip_non_empty)


class OTPResult(Gmail94ResponseModel):
    otp: str
    otps: list[str] = Field(default_factory=list)
    is_new: bool | None = None

    _validate_otp = field_validator("otp")(_strip_non_empty)

