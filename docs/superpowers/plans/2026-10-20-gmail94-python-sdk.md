# Gmail94 Async Python SDK Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a typed internal asynchronous Python SDK for the four documented Gmail94 endpoints, including safe automatic OTP polling.

**Architecture:** `Gmail94Client` exposes a compact flat API and owns or borrows one `httpx.AsyncClient`. A separate transport injects authentication, applies safe retry rules, redacts secrets, and returns decoded JSON; the client performs endpoint-specific Pydantic parsing because Gmail94 has three incompatible response envelopes. Polling stays in the client and uses the event loop's monotonic clock plus non-blocking sleep.

**Tech Stack:** Python 3.11+, httpx, Pydantic v2, Hatchling, pytest, pytest-asyncio, respx, Ruff, mypy strict

**Spec:** `docs/superpowers/specs/2026-10-20-gmail94-python-sdk-design.md`

## Global Constraints

- Support Python 3.11 or newer and expose an async-only API.
- Use import package and distribution name `gmail94` with a `src/` layout.
- Limit runtime dependencies to `httpx>=0.27,<1` and `pydantic>=2.7,<3`.
- Default base URL is exactly `https://gmail94.com/api`; default HTTP timeout is 30 seconds.
- Default idempotent-read policy is 3 total attempts with linear backoff `0.5 * completed_attempt` seconds.
- Never retry `create_otp_order()` automatically, even though the server uses GET.
- Default OTP polling timeout is 120 seconds and interval is 3 seconds; both must be positive.
- Send `token` as a query parameter only to authenticated endpoints; `/services` remains token-free.
- Never expose the token in logs, exception messages, retained payloads, or diagnostic URLs.
- Preserve OTPs as strings; represent profile money and service prices as `Decimal`.
- Accept unknown response fields while requiring the documented fields used by callers.
- Do not implement the undocumented "Mua Tài Khoản Email" operation.
- Do not add a synchronous client, CLI, browser automation, PyPI publishing, or application workflow.

## Review Focus

- OTP values such as `"03909"` must retain the leading zero — pinned by `test_response_models_preserve_money_and_otp_types` in Task 1.
- A services request must not leak the client token in its query string — pinned by `test_get_profile_is_authenticated_but_services_are_public` in Task 3.
- A failed order-creation request must make exactly one network attempt — pinned by `test_create_order_is_never_retried` in Task 4.
- A token repeated inside nested server payloads or messages must still be redacted — pinned by `test_api_errors_and_logs_redact_token_everywhere` in Task 2.
- HTTP 404 means pending only inside `wait_for_otp()`; direct `read_otp()` remains strict — pinned by `test_read_otp_raises_on_404` in Task 4 and `test_wait_for_otp_retries_404_then_returns` in Task 5.

## File Map

```text
pyproject.toml                         # Build metadata and tool configuration
.gitignore                             # Python/build/local-secret exclusions
README.md                              # Vietnamese internal usage guide
examples/otp_flow.py                   # Runnable create-and-wait example
src/gmail94/__init__.py                # Stable public exports
src/gmail94/client.py                  # Lifecycle, endpoint API, endpoint parsing, polling
src/gmail94/config.py                  # RetryConfig and PollingConfig
src/gmail94/exceptions.py              # Typed public exception hierarchy
src/gmail94/models.py                  # Typed permissive response models
src/gmail94/transport.py               # HTTP, auth, retry, JSON decoding, redaction
src/gmail94/py.typed                   # PEP 561 marker
tests/test_foundation.py               # Config, exception, and model contracts
tests/test_transport.py                # Transport, retry, error, and redaction contracts
tests/test_client.py                   # Lifecycle and read-only endpoints
tests/test_otp.py                      # Create/read endpoint behavior and safety
tests/test_polling.py                  # Polling success, timeout, and cancellation
tests/test_public_api.py               # Exports, marker, examples, integration opt-in
tests/integration/test_live_api.py      # Read-only live smoke test
```

---

### Task 1: Establish the Package Foundation and Typed Contracts

**Files:**
- Create: `pyproject.toml`
- Create: `src/gmail94/__init__.py`
- Create: `src/gmail94/config.py`
- Create: `src/gmail94/exceptions.py`
- Create: `src/gmail94/models.py`
- Test: `tests/test_foundation.py`

**Interfaces:**
- Consumes: No earlier task interfaces.
- Produces: `RetryConfig(max_attempts: int = 3, backoff_seconds: float = 0.5)`, `PollingConfig(timeout: float = 120.0, interval: float = 3.0)`, `Profile`, `Service`, `OTPOrder`, `OTPResult`, and the complete `Gmail94Error` hierarchy used by all later tasks.

- [ ] **Step 1: Create project and test configuration**

Create `pyproject.toml` with Hatchling, project version `0.1.0`, Python `>=3.11`, the exact runtime dependency bounds from Global Constraints, and a `dev` extra containing `build>=1.2,<2`, `mypy>=1.10,<2`, `pytest>=8,<10`, `pytest-asyncio>=0.23,<2`, `respx>=0.21,<1`, and `ruff>=0.6,<1`. Configure Hatchling for `src/gmail94`, pytest with `asyncio_mode = "auto"` and `pythonpath = ["src"]`, Ruff for Python 3.11 with `E,F,I,UP,B,ASYNC`, and mypy strict for package `gmail94`. Create an empty `src/gmail94/__init__.py` so the editable installation can resolve the package before its modules exist.

- [ ] **Step 2: Install the editable development package**

Run: `python -m pip install -e ".[dev]"`
Expected: installation succeeds and resolves only the declared runtime/development dependencies.

- [ ] **Step 3: Write the failing foundation tests**

Add tests with these exact contracts:

```python
def test_config_defaults_and_validation() -> None:
    assert RetryConfig() == RetryConfig(max_attempts=3, backoff_seconds=0.5)
    assert PollingConfig() == PollingConfig(timeout=120.0, interval=3.0)
    with pytest.raises(Gmail94ValidationError):
        RetryConfig(max_attempts=0)
    with pytest.raises(Gmail94ValidationError):
        PollingConfig(interval=0)

def test_response_models_preserve_money_and_otp_types() -> None:
    assert Profile(name="n", email="e", money="969500").money == Decimal("969500")
    assert Service(id=3, name="facebook", slug="facebook", price="1000").price == Decimal("1000")
    assert OTPResult(otp="03909").otp == "03909"

def test_response_models_allow_extra_fields() -> None:
    profile = Profile(name="n", email="e", money="1", future_field=True)
    assert profile.model_extra == {"future_field": True}
```

Also assert that empty `Profile.name`, `Profile.email`, `Service.slug`, `OTPOrder.email`, `OTPOrder.order_id`, and `OTPResult.otp` fail model validation, and that `Gmail94APIError` retains `status_code` and `payload` while `Gmail94OTPTimeoutError` retains `order_id` and `timeout`.

- [ ] **Step 4: Run the foundation tests to verify they fail**

Run: `python -m pytest tests/test_foundation.py -q`
Expected: FAIL because `gmail94.config`, `gmail94.exceptions`, and `gmail94.models` do not exist.

- [ ] **Step 5: Implement configuration, models, and exceptions**

In `config.py`, implement frozen slotted dataclasses with the signatures from Interfaces. Reject booleans/non-integers for `max_attempts`, values below 1, negative/non-finite backoff, and non-positive/non-finite polling values by raising `Gmail94ValidationError`.

In `models.py`, define a shared Pydantic base with `ConfigDict(extra="allow")`, then the four exact model signatures from Interfaces. Make `Service.description: str | None = None`; validate documented string identifiers as non-empty after trimming without adding `email-validator`.

In `exceptions.py`, implement:

```python
class Gmail94Error(Exception): ...
class Gmail94ValidationError(Gmail94Error, ValueError): ...
class Gmail94ConnectionError(Gmail94Error): ...
class Gmail94ResponseError(Gmail94Error): ...

class Gmail94APIError(Gmail94Error):
    def __init__(self, message: str, *, status_code: int | None = None, payload: Any = None) -> None: ...

class Gmail94OTPTimeoutError(Gmail94Error):
    def __init__(self, order_id: str, timeout: float) -> None: ...
```

- [ ] **Step 6: Run the foundation tests**

Run: `python -m pytest tests/test_foundation.py -q`
Expected: PASS.

- [ ] **Step 7: Run focused static checks**

Run: `python -m ruff check src/gmail94/config.py src/gmail94/exceptions.py src/gmail94/models.py tests/test_foundation.py && python -m mypy src/gmail94/config.py src/gmail94/exceptions.py src/gmail94/models.py`
Expected: both commands exit 0.

- [ ] **Step 8: Commit the foundation**

```bash
git add pyproject.toml src/gmail94 tests/test_foundation.py
git commit -m "feat: add Gmail94 typed package foundation"
```

---

### Task 2: Add the Secure HTTP Transport

**Files:**
- Create: `src/gmail94/transport.py`
- Test: `tests/test_transport.py`

**Interfaces:**
- Consumes: `RetryConfig`, `Gmail94APIError`, `Gmail94ConnectionError`, and `Gmail94ResponseError` from Task 1.
- Produces: `Transport(base_url: str, token: str, http_client: httpx.AsyncClient, retry: RetryConfig)` and `await Transport.request_json(method, path, *, params=None, authenticated=True, idempotent=False) -> Any`.

- [ ] **Step 1: Write the failing transport tests**

Cover these named contracts with `respx` and `httpx.Response`:

```python
@pytest.mark.asyncio
async def test_authenticated_request_injects_token() -> None:
    payload = await transport.request_json("GET", "profile", idempotent=True)
    assert payload["success"] is True
    assert route.calls[0].request.url.params["token"] == "secret-token"

@pytest.mark.asyncio
async def test_idempotent_request_retries_5xx_then_succeeds() -> None:
    assert await transport.request_json("GET", "profile", idempotent=True) == success_payload
    assert route.call_count == 3
    assert sleep.await_args_list == [call(0.5), call(1.0)]

@pytest.mark.asyncio
async def test_api_errors_and_logs_redact_token_everywhere(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(Gmail94APIError) as raised:
        await transport.request_json("GET", "profile", idempotent=True)
    rendered = f"{raised.value} {raised.value.payload} {caplog.text}"
    assert "secret-token" not in rendered
    assert "[REDACTED]" in rendered
```

Also test: `authenticated=False` omits the token; network failures become `Gmail94ConnectionError` after the allowed attempts; invalid 2xx JSON becomes `Gmail94ResponseError`; HTTP errors and explicit `success=false`/`status=false` become `Gmail94APIError`; 400/403 are not retried.

- [ ] **Step 2: Run the transport tests to verify they fail**

Run: `python -m pytest tests/test_transport.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'gmail94.transport'`.

- [ ] **Step 3: Implement `Transport` and redaction helpers**

Define query aliases that accept `str | int | float | bool | None`. Normalize `base_url` by removing trailing `/`; construct endpoint URLs with exactly one separator. For authenticated calls, copy caller params and add `token` without mutating the caller mapping.

`request_json()` must use `retry.max_attempts` only when `idempotent=True`; otherwise use one attempt. Retry `httpx.RequestError` and HTTP 5xx, call an internal async `_backoff(attempt: int) -> None`, and parse the final response.

The parser must decode JSON, reject non-mapping top-level payloads, extract a string `message` when present, and raise on HTTP errors or explicit false success flags. Redaction must recursively replace sensitive-key values and every occurrence of the exact client token in nested strings. Log only method, relative path, and redacted params/payload—never `response.request.url` or an unredacted full URL.

- [ ] **Step 4: Run the transport tests**

Run: `python -m pytest tests/test_transport.py -q`
Expected: PASS.

- [ ] **Step 5: Run regression and static checks**

Run: `python -m pytest tests/test_foundation.py tests/test_transport.py -q && python -m ruff check src tests/test_foundation.py tests/test_transport.py && python -m mypy src/gmail94`
Expected: all commands exit 0.

- [ ] **Step 6: Commit the transport**

```bash
git add src/gmail94/transport.py tests/test_transport.py
git commit -m "feat: add secure Gmail94 HTTP transport"
```

---

### Task 3: Implement Client Lifecycle, Profile, and Services

**Files:**
- Create: `src/gmail94/client.py`
- Test: `tests/test_client.py`

**Interfaces:**
- Consumes: `Transport`, `RetryConfig`, `PollingConfig`, `Profile`, `Service`, and Task 1 exceptions.
- Produces: `Gmail94Client.__init__`, async context management, `aclose()`, `get_profile() -> Profile`, and `list_services() -> list[Service]`.

- [ ] **Step 1: Write failing client lifecycle and read-only endpoint tests**

Pin these public behaviors:

```python
@pytest.mark.asyncio
async def test_get_profile_is_authenticated_but_services_are_public() -> None:
    profile = await client.get_profile()
    services = await client.list_services()
    assert profile.money == Decimal("969500")
    assert services[0].slug == "facebook"
    assert profile_route.calls[0].request.url.params["token"] == "secret-token"
    assert "token" not in services_route.calls[0].request.url.params

@pytest.mark.asyncio
async def test_client_closes_only_an_owned_http_client() -> None:
    async with Gmail94Client(token="secret-token") as owned:
        owned_http = owned.http_client
    assert owned_http.is_closed
    async with httpx.AsyncClient() as external:
        async with Gmail94Client(token="secret-token", http_client=external):
            pass
        assert not external.is_closed
```

Also assert empty/whitespace token and base URL raise `Gmail94ValidationError`, `base_url` is normalized, malformed/missing `data` is `Gmail94ResponseError`, and extra response fields survive model parsing.

- [ ] **Step 2: Run the client tests to verify they fail**

Run: `python -m pytest tests/test_client.py -q`
Expected: FAIL with `ModuleNotFoundError: No module named 'gmail94.client'`.

- [ ] **Step 3: Implement `Gmail94Client` lifecycle and constructor**

Use this exact constructor surface:

```python
def __init__(
    self,
    token: str,
    *,
    base_url: str = "https://gmail94.com/api",
    timeout: float | httpx.Timeout = 30.0,
    retry: RetryConfig | None = None,
    polling: PollingConfig | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> None: ...
```

Expose read-only `base_url`, `http_client`, `retry`, `polling`, and `transport` properties. Implement `__aenter__() -> Self`, `__aexit__(...) -> None`, and `aclose() -> None`; close only an owned client.

- [ ] **Step 4: Implement the profile and services methods**

`get_profile()` calls `request_json("GET", "profile", idempotent=True)`, requires a mapping `data`, and validates `Profile`. `list_services()` calls `request_json("GET", "services", authenticated=False, idempotent=True)`, requires list `data`, and validates `list[Service]`. Convert all Pydantic validation failures and structural mismatches to `Gmail94ResponseError` with endpoint context.

- [ ] **Step 5: Run the client tests and regression suite**

Run: `python -m pytest tests/test_foundation.py tests/test_transport.py tests/test_client.py -q`
Expected: PASS.

- [ ] **Step 6: Run focused static checks**

Run: `python -m ruff check src/gmail94/client.py tests/test_client.py && python -m mypy src/gmail94`
Expected: both commands exit 0.

- [ ] **Step 7: Commit lifecycle and read-only endpoints**

```bash
git add src/gmail94/client.py tests/test_client.py
git commit -m "feat: add Gmail94 profile and services client"
```

---

### Task 4: Implement Raw OTP Order and Read Methods

**Files:**
- Modify: `src/gmail94/client.py`
- Test: `tests/test_otp.py`

**Interfaces:**
- Consumes: Task 3 `Gmail94Client`, Task 2 `Transport.request_json`, and Task 1 `OTPOrder`, `OTPResult`, `Gmail94ValidationError`, `Gmail94APIError`, `Gmail94ResponseError`.
- Produces: `create_otp_order(*, service: str) -> OTPOrder` and `read_otp(*, order_id: str, service: str) -> OTPResult` for Task 5.

- [ ] **Step 1: Write failing raw OTP endpoint tests**

Use these exact contracts:

```python
@pytest.mark.asyncio
async def test_create_order_parses_documented_response() -> None:
    order = await client.create_otp_order(service="facebook")
    assert order == OTPOrder(email="user@gmail.com", order_id="68bdb654d878a")
    assert dict(route.calls[0].request.url.params) == {
        "service": "facebook", "token": "secret-token"
    }

@pytest.mark.asyncio
async def test_create_order_is_never_retried() -> None:
    with pytest.raises(Gmail94APIError):
        await client.create_otp_order(service="facebook")
    assert route.call_count == 1

@pytest.mark.asyncio
async def test_read_otp_preserves_leading_zero() -> None:
    assert await client.read_otp(order_id="order-1", service="facebook") == OTPResult(otp="03909")

@pytest.mark.asyncio
async def test_read_otp_raises_on_404() -> None:
    with pytest.raises(Gmail94APIError, match="Resource not found") as raised:
        await client.read_otp(order_id="missing", service="facebook")
    assert raised.value.status_code == 404
```

Also assert whitespace service/order IDs fail before any request, missing/non-string/empty OTP or malformed order `data` becomes `Gmail94ResponseError`, and both an HTTP 500 response and `httpx.ConnectError` make exactly one create-order attempt.

- [ ] **Step 2: Run the OTP tests to verify they fail**

Run: `python -m pytest tests/test_otp.py -q`
Expected: FAIL because `Gmail94Client` has no OTP methods.

- [ ] **Step 3: Implement `create_otp_order()`**

Validate `service` as a stripped non-empty string. Call `request_json("GET", "otp/create", params={"service": service}, idempotent=False)` and validate mapping `data` as `OTPOrder`. Do not catch and retry ambiguous connection failures.

- [ ] **Step 4: Implement strict `read_otp()`**

Validate both inputs. Call `request_json("GET", "otp/read", params={"order_id": order_id, "service": service}, idempotent=True)` and validate the top-level `otp` value through `OTPResult`. Let all `Gmail94APIError`, including 404, propagate unchanged.

- [ ] **Step 5: Run OTP tests and regression suite**

Run: `python -m pytest tests/test_foundation.py tests/test_transport.py tests/test_client.py tests/test_otp.py -q`
Expected: PASS.

- [ ] **Step 6: Run focused static checks**

Run: `python -m ruff check src/gmail94/client.py tests/test_otp.py && python -m mypy src/gmail94`
Expected: both commands exit 0.

- [ ] **Step 7: Commit raw OTP operations**

```bash
git add src/gmail94/client.py tests/test_otp.py
git commit -m "feat: add Gmail94 OTP order and read methods"
```

---

### Task 5: Add Non-Blocking OTP Polling

**Files:**
- Modify: `src/gmail94/client.py`
- Test: `tests/test_polling.py`

**Interfaces:**
- Consumes: `Gmail94Client.read_otp()`, `PollingConfig`, `Gmail94APIError.status_code`, and `Gmail94OTPTimeoutError`.
- Produces: `wait_for_otp(*, order_id: str, service: str, timeout: float | None = None, poll_interval: float | None = None) -> OTPResult`.

- [ ] **Step 1: Write failing polling tests**

Patch module-level imports of `get_running_loop` and `sleep` for deterministic time. Pin these behaviors:

```python
@pytest.mark.asyncio
async def test_wait_for_otp_retries_404_then_returns(monkeypatch: pytest.MonkeyPatch) -> None:
    client.read_otp = AsyncMock(side_effect=[
        Gmail94APIError("Resource not found", status_code=404),
        OTPResult(otp="03909"),
    ])
    sleep = AsyncMock()
    monkeypatch.setattr(client_module, "sleep", sleep)
    result = await client.wait_for_otp(order_id="order-1", service="facebook")
    assert result.otp == "03909"
    sleep.assert_awaited_once_with(3.0)

@pytest.mark.asyncio
async def test_wait_for_otp_times_out_at_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    # Fake clock starts at 0; fake sleep advances it by the requested delay.
    with pytest.raises(Gmail94OTPTimeoutError) as raised:
        await client.wait_for_otp(
            order_id="order-1", service="facebook", timeout=5.0, poll_interval=3.0
        )
    assert raised.value.order_id == "order-1"
    assert raised.value.timeout == 5.0
    assert fake_sleep.await_args_list == [call(3.0), call(2.0)]
```

Also assert HTTP 400/403/500 and `Gmail94ResponseError` propagate without another poll, `asyncio.CancelledError` propagates, per-call values override `PollingConfig`, and non-positive/non-finite timeout or interval fails before calling `read_otp()`.

- [ ] **Step 2: Run the polling tests to verify they fail**

Run: `python -m pytest tests/test_polling.py -q`
Expected: FAIL because `Gmail94Client` has no `wait_for_otp()`.

- [ ] **Step 3: Implement `wait_for_otp()`**

Import `get_running_loop` and `sleep` directly from `asyncio` so tests can patch them without altering the global module. Validate identifiers and resolve `None` values from `self.polling`. Record `deadline = get_running_loop().time() + timeout`, call `read_otp()` immediately, and catch only `Gmail94APIError` with `status_code == 404`. Sleep for `min(poll_interval, remaining)`; if no time remains before or after that sleep, raise `Gmail94OTPTimeoutError(order_id, timeout)`. Do not catch `CancelledError` or any non-404 exception.

- [ ] **Step 4: Run the polling tests**

Run: `python -m pytest tests/test_polling.py -q`
Expected: PASS with deterministic fake-clock tests and no real waiting.

- [ ] **Step 5: Run the complete current suite and static checks**

Run: `python -m pytest tests -q && python -m ruff check src tests && python -m mypy src/gmail94`
Expected: all commands exit 0.

- [ ] **Step 6: Commit polling**

```bash
git add src/gmail94/client.py tests/test_polling.py
git commit -m "feat: add asynchronous OTP polling"
```

---

### Task 6: Finalize Public API, Documentation, and Verification

**Files:**
- Create: `.gitignore`
- Create: `README.md`
- Create: `examples/otp_flow.py`
- Modify: `src/gmail94/__init__.py`
- Create: `src/gmail94/py.typed`
- Create: `tests/test_public_api.py`
- Create: `tests/integration/test_live_api.py`

**Interfaces:**
- Consumes: Every public type and method produced by Tasks 1–5.
- Produces: Stable package-level imports, PEP 561 typing marker, Vietnamese internal documentation, a runnable example, and opt-in read-only integration verification.

- [ ] **Step 1: Write failing public-surface tests**

Assert this exact export set is present in `gmail94.__all__` and as module attributes:

```python
EXPECTED_EXPORTS = {
    "Gmail94Client", "RetryConfig", "PollingConfig",
    "Profile", "Service", "OTPOrder", "OTPResult",
    "Gmail94Error", "Gmail94ValidationError", "Gmail94ConnectionError",
    "Gmail94APIError", "Gmail94ResponseError", "Gmail94OTPTimeoutError",
}
```

Also assert `src/gmail94/py.typed` exists, `examples/otp_flow.py` compiles, and a subprocess run of `tests/integration/test_live_api.py` reports one skipped test when `GMAIL94_RUN_INTEGRATION` and `GMAIL94_TOKEN` are absent.

- [ ] **Step 2: Run public-surface tests to verify they fail**

Run: `python -m pytest tests/test_public_api.py -q`
Expected: FAIL because exports, marker, example, and integration test are not complete.

- [ ] **Step 3: Finalize exports, typing marker, and ignore rules**

Re-export only `EXPECTED_EXPORTS` from `src/gmail94/__init__.py`, create the empty `py.typed` marker, and add `.gitignore` entries for virtual environments, Python/tool caches, coverage output, `.env`, `build/`, `dist/`, and wheel/egg metadata.

- [ ] **Step 4: Add the read-only integration smoke test**

`tests/integration/test_live_api.py` must skip at module level unless both `GMAIL94_RUN_INTEGRATION=1` and non-empty `GMAIL94_TOKEN` are set. Its only live operations are:

```python
async with Gmail94Client(token=os.environ["GMAIL94_TOKEN"]) as client:
    profile = await client.get_profile()
    services = await client.list_services()
assert profile.email
assert services
```

It must never call `create_otp_order()`, `read_otp()`, or `wait_for_otp()`.

- [ ] **Step 5: Write the runnable example and Vietnamese README**

`examples/otp_flow.py` must read `GMAIL94_TOKEN` from the environment, select a service slug supplied near the top of the file, create one order, and call `wait_for_otp()` in `asyncio.run(main())`. Do not embed a real token.

`README.md` must cover: local editable installation, Python 3.11 requirement, the four endpoint methods, create-and-wait quick start, defaults and overrides, exception handling, internal integration-test opt-in, token secrecy, duplicate-order retry warning, endpoint coverage table, and the explicit exclusion of undocumented "Mua Tài Khoản Email". Keep its complete quick-start block identical to `examples/otp_flow.py` apart from comments, so the example compilation test also checks the README workflow.

- [ ] **Step 6: Run public-surface and complete tests**

Run: `python -m pytest tests/test_public_api.py -q && python -m pytest tests -q`
Expected: both commands pass; the live integration module is skipped by default.

- [ ] **Step 7: Run final quality gates and build**

Run: `python -m ruff check . && python -m mypy src/gmail94 && python -m build`
Expected: Ruff and mypy exit 0; build creates both an sdist and wheel under `dist/`.

- [ ] **Step 8: Verify the built wheel contains typing metadata**

Run: `python -c "import zipfile,glob; p=glob.glob('dist/*.whl')[0]; z=zipfile.ZipFile(p); assert any(n.endswith('gmail94/py.typed') for n in z.namelist())"`
Expected: command exits 0.

- [ ] **Step 9: Commit the finished SDK surface and documentation**

```bash
git add .gitignore README.md examples src/gmail94/__init__.py src/gmail94/py.typed tests/test_public_api.py tests/integration/test_live_api.py
git commit -m "docs: finalize Gmail94 SDK usage and verification"
```

