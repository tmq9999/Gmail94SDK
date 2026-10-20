from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

from .exceptions import Gmail94ValidationError


def _finite_number(value: object) -> bool:
    return not isinstance(value, bool) and isinstance(value, (int, float)) and isfinite(value)


@dataclass(frozen=True, slots=True)
class RetryConfig:
    max_attempts: int = 3
    backoff_seconds: float = 0.5

    def __post_init__(self) -> None:
        if (
            isinstance(self.max_attempts, bool)
            or not isinstance(self.max_attempts, int)
            or self.max_attempts < 1
        ):
            raise Gmail94ValidationError("max_attempts must be an integer of at least 1")
        if not _finite_number(self.backoff_seconds) or self.backoff_seconds < 0:
            raise Gmail94ValidationError("backoff_seconds must be a finite number of at least 0")


@dataclass(frozen=True, slots=True)
class PollingConfig:
    timeout: float = 120.0
    interval: float = 3.0

    def __post_init__(self) -> None:
        if not _finite_number(self.timeout) or self.timeout <= 0:
            raise Gmail94ValidationError("timeout must be a positive finite number")
        if not _finite_number(self.interval) or self.interval <= 0:
            raise Gmail94ValidationError("interval must be a positive finite number")

