# Gmail94 Async Python SDK — Design Specification

Date: 2026-10-20

## 1. Purpose

Build a reusable internal asynchronous Python SDK for the Gmail94 API. The SDK will be
used by automation projects that need to inspect account balance, discover supported OTP
services, create a temporary-email order, and wait for an OTP without blocking the event
loop.

The SDK targets Python 3.11 or newer. It uses `httpx.AsyncClient` for HTTP and Pydantic v2
for typed response models. Its public API is intentionally small and follows the conventions
of the sibling `GPMLoginAPI` SDK where those conventions fit Gmail94.

Source documentation:
<https://documenter.getpostman.com/view/6807343/2sB3Hkrg9G>

## 2. Scope

### Included

- `GET /profile` — retrieve the authenticated Gmail94 profile and balance.
- `GET /services` — retrieve the public list of supported OTP services and prices.
- `GET /otp/create` — create an OTP email order for a service.
- `GET /otp/read` — read the OTP for an existing order.
- `wait_for_otp()` — poll asynchronously until an OTP is available or a deadline expires.
- Typed response models, local input validation, typed exceptions, configurable HTTP
  behavior, safe logging, unit tests, an opt-in integration smoke test, and Vietnamese
  usage documentation.
- Internal installation from a local path or Git repository.

### Excluded

- The undocumented "Mua Tài Khoản Email" operation. The published Postman collection has
  no URL, parameters, or response examples for this item. It will be added only after a
  usable contract is available.
- A synchronous client, CLI, graphical interface, or application-specific workflow.
- Publishing automation, semantic-release configuration, or PyPI deployment.
- Browser automation and scraping of the Gmail94 website.
- Reverse engineering behavior not represented by the published API contract.

## 3. Package Architecture

The distribution and import package are both named `gmail94`. `Gmail94Client` is the single
public entry point and owns one reusable `httpx.AsyncClient` unless a caller supplies one.

```text
src/gmail94/
  __init__.py
  client.py
  transport.py
  models.py
  config.py
  exceptions.py
  py.typed
```

Responsibilities:

- `client.py`: async lifecycle, public endpoint methods, input validation, and OTP polling.
- `transport.py`: URL construction, token injection, HTTP execution, safe retry boundaries,
  response decoding, and redacted diagnostics.
- `models.py`: permissive Pydantic response models for profile, services, orders, and OTP.
- `config.py`: immutable retry and polling configuration with validated values.
- `exceptions.py`: the public exception hierarchy and structured API error context.
- `__init__.py`: stable public exports only.

Four endpoints do not justify resource namespaces. Direct client methods keep the interface
compact while transport and models remain independently testable.

## 4. Public Interface

The primary workflow is:

```python
from gmail94 import Gmail94Client

async with Gmail94Client(token="...") as client:
    profile = await client.get_profile()
    services = await client.list_services()
    order = await client.create_otp_order(service="facebook")
    result = await client.wait_for_otp(
        order_id=order.order_id,
        service="facebook",
        timeout=120.0,
        poll_interval=3.0,
    )
    print(result.otp)
```

The client exposes these methods:

```python
async def get_profile() -> Profile: ...
async def list_services() -> list[Service]: ...
async def create_otp_order(*, service: str) -> OTPOrder: ...
async def read_otp(*, order_id: str, service: str) -> OTPResult: ...
async def wait_for_otp(
    *,
    order_id: str,
    service: str,
    timeout: float | None = None,
    poll_interval: float | None = None,
) -> OTPResult: ...
async def aclose() -> None: ...
```

`Gmail94Client` accepts a required non-empty `token`, an overridable `base_url` defaulting
to `https://gmail94.com/api`, HTTP timeout configuration, retry configuration, polling
configuration, and an optional external `httpx.AsyncClient`. The SDK closes only HTTP
clients it created itself.

## 5. Models and Compatibility

The response models are:

- `Profile(name: str, email: str, money: Decimal)`
- `Service(id: int, name: str, slug: str, price: Decimal, description: str | None)`
- `OTPOrder(email: str, order_id: str)`
- `OTPResult(otp: str)`

Money and service prices use `Decimal` because the API returns numeric values as strings
and they represent currency. OTP values remain strings so leading zeroes are preserved.
Email values are validated as non-empty strings without adding the optional
`email-validator` dependency. Response models permit unknown fields for forward
compatibility but still require the documented fields used by callers.

The API currently has multiple success shapes:

- Profile and order: `{ "success": true, "data": ... }`
- OTP read: `{ "success": true, "otp": "03909" }`
- Services: `{ "status": true, "data": [...], "message": ... }`

Transport parsing therefore uses endpoint-specific success decoders instead of forcing all
responses into one common envelope.

## 6. HTTP, Authentication, and Retry

Authenticated requests send the token only as the documented `token` query parameter.
`GET /services` is public and does not receive the token. Empty tokens, service slugs, and
order IDs fail locally before a request is sent.

Default HTTP behavior:

- Request timeout: 30 seconds.
- Idempotent request attempts: at most 3.
- Linear retry backoff: 0.5 seconds multiplied by the completed attempt number.
- Retry idempotent reads on network failures and HTTP 5xx responses.
- Do not retry HTTP 400 or 403 responses.

`get_profile()`, `list_services()`, and `read_otp()` are idempotent reads. Although Gmail94
documents `GET /otp/create`, creating an order is a state-changing operation that may spend
balance. `create_otp_order()` therefore makes exactly one HTTP attempt and never retries
automatically. This prevents an ambiguous network failure from creating duplicate orders.

The transport never puts the token into log output or an exception message. Structured
error payloads are recursively redacted for keys such as `token`, `authorization`,
`password`, and `api_key`. URLs included in diagnostics have sensitive query values
removed.

## 7. OTP Polling

Default polling behavior is a 120-second overall timeout and a 3-second interval. Per-call
arguments override the client-level `PollingConfig` values. Both values must be positive.

`wait_for_otp()` performs this sequence:

1. Validate the order ID, service, timeout, and interval.
2. Record a deadline using the event loop's monotonic clock.
3. Call `read_otp()` immediately.
4. Return as soon as a non-empty OTP is parsed.
5. Treat HTTP 404 from the read endpoint as "not available yet," sleep without blocking the
   event loop, and retry while time remains.
6. Propagate validation errors, HTTP 400/403 responses, exhausted transport failures,
   malformed responses, and task cancellation immediately.
7. Raise `Gmail94OTPTimeoutError` when the deadline expires. The exception includes the
   order ID and timeout but never the token.

The direct `read_otp()` method does not reinterpret 404; it raises `Gmail94APIError`
immediately. This lets callers distinguish strict one-shot reads from polling behavior.
Treating 404 as pending in `wait_for_otp()` can make an invalid order ID wait until the
deadline, but avoids stopping before a delayed OTP arrives.

## 8. Exceptions

The public hierarchy is:

```text
Gmail94Error
├── Gmail94ValidationError
├── Gmail94ConnectionError
├── Gmail94APIError
├── Gmail94ResponseError
└── Gmail94OTPTimeoutError
```

- `Gmail94ValidationError`: invalid locally detectable configuration or method input.
- `Gmail94ConnectionError`: timeout, DNS, TLS, or other `httpx` request failures after any
  allowed retries.
- `Gmail94APIError`: non-success HTTP status or an explicit failure payload; retains status
  code, a safe message, and a redacted payload.
- `Gmail94ResponseError`: invalid JSON, contradictory success flags, missing required data,
  or a response that cannot be parsed into the documented model.
- `Gmail94OTPTimeoutError`: OTP was not available before the polling deadline.

## 9. Testing Strategy

Unit tests use `pytest`, `pytest-asyncio`, and `respx`. They cover:

- Exact HTTP method, path, authentication, and query serialization for all four endpoints.
- The profile/order, OTP, and services response shapes.
- Decimal conversion, OTP leading zeroes, nullable service descriptions, and permissive
  extra response fields.
- Local validation without outgoing requests.
- Connection errors, API errors, invalid JSON, explicit failure envelopes, and model errors.
- Retry count and backoff for idempotent reads.
- The one-attempt guarantee for order creation on HTTP and connection failures.
- Polling success after one or more 404 responses, timeout behavior, immediate propagation
  of non-404 errors, and cancellation propagation.
- Token redaction from logs, URLs, exception messages, and retained payloads.
- Async context-manager lifecycle and ownership of external HTTP clients.
- Public exports, the `py.typed` marker, and compilation of README examples.

Integration tests are opt-in through an environment variable. The default smoke test is
read-only: it may retrieve the profile and services but must not create an order. Tests that
spend balance require a separate explicit opt-in and are not part of ordinary verification.

## 10. Internal Packaging and Documentation

The project uses `pyproject.toml`, Hatchling, and a `src/` layout. Runtime dependencies are
limited to `httpx` and Pydantic. Development dependencies include build, mypy, pytest,
pytest-asyncio, respx, and Ruff.

The Vietnamese README documents local/Git installation, client lifecycle, all four endpoint
methods, the recommended create-and-wait workflow, configuration, exception handling,
security guidance, and an endpoint coverage table. It explicitly records that "Mua Tài
Khoản Email" is not implemented because its published API contract is empty.

## 11. Acceptance Criteria

The initial SDK is complete when:

- All four documented endpoints have typed async methods and passing unit tests.
- `wait_for_otp()` polls without blocking, preserves leading zeroes, returns on success, and
  raises a typed timeout error at the configured deadline.
- Order creation is never retried automatically.
- Authentication is applied only where documented and token values never appear in logs or
  exceptions.
- The client manages owned and externally supplied HTTP clients correctly.
- Forward-compatible response fields do not break otherwise valid responses.
- Ruff, mypy strict mode, the complete non-integration test suite, and package build pass.
- README examples compile and accurately match the public API.

