# Gmail94 Async Python SDK

SDK Python bất đồng bộ, có kiểu dữ liệu rõ ràng, dành cho các automation nội bộ sử dụng
Gmail94. SDK hỗ trợ bốn endpoint đã được Gmail94 công bố và có sẵn cơ chế polling OTP không
chặn event loop.

## Yêu cầu

- Python 3.11 trở lên.
- API token do Gmail94 cung cấp.
- Không ghi token vào source code, log hoặc file `.env` được commit.

## Cài đặt nội bộ

Từ một dự án khác trong cùng máy:

```powershell
python -m pip install -e "D:\GeminiWorkspaceNew\GPT_Tool\Gmail94"
```

Hoặc cài trực tiếp từ Git repository nội bộ bằng URL do nhóm quản lý repository cung cấp.

## Luồng tạo email và chờ OTP

Đặt token trong biến môi trường `GMAIL94_TOKEN`, sau đó chạy luồng sau. Mã này cũng nằm tại
`examples/otp_flow.py`.

```python
from __future__ import annotations

import asyncio
import os

from gmail94 import Gmail94Client

SERVICE = "facebook"


async def main() -> None:
    token = os.environ["GMAIL94_TOKEN"]
    async with Gmail94Client(token=token) as client:
        order = await client.create_otp_order(service=SERVICE)
        print(f"Email: {order.email}")
        result = await client.wait_for_otp(
            order_id=order.order_id,
            service=SERVICE,
        )
        print(f"OTP: {result.otp}")
        print(f"OTP mới: {result.is_new}")
        print(f"Tất cả OTP: {result.otps}")


if __name__ == "__main__":
    asyncio.run(main())
```

`wait_for_otp()` gọi `read_otp()` ngay lập tức, sau đó mặc định thử lại mỗi 3 giây trong tối
đa 120 giây khi server trả HTTP 404. OTP được giữ ở dạng `str`, vì vậy mã như `03909` không
bị mất số 0 đầu. Response thực tế còn có `OTPResult.is_new` để báo mã có mới so với lần đọc
trước hay không và `OTPResult.otps` chứa danh sách mã server đã ghi nhận. Hai trường này lần
lượt là `None` và danh sách rỗng nếu server trả response theo mẫu cũ chỉ có `otp`.

`wait_for_otp()` vẫn trả ngay khi server cung cấp một OTP, kể cả `is_new=False`; ứng dụng có
thể kiểm tra metadata này nếu chỉ muốn chấp nhận mã mới.

## Public API

| SDK method | Gmail94 endpoint | Xác thực | Retry tự động |
| --- | --- | --- | --- |
| `get_profile()` | `GET /profile` | Token query | Lỗi mạng và 5xx |
| `list_services()` | `GET /services` | Không gửi token | Lỗi mạng và 5xx |
| `create_otp_order(service=...)` | `GET /otp/create` | Token query | **Không bao giờ** |
| `read_otp(order_id=..., service=...)` | `GET /otp/read` | Token query | Lỗi mạng và 5xx |
| `wait_for_otp(...)` | Poll `GET /otp/read` | Token query | Poll riêng cho 404 |

`create_otp_order()` là thao tác thay đổi trạng thái và có thể trừ tiền dù API dùng HTTP GET.
SDK cố ý chỉ gửi đúng một request. Nếu kết nối bị ngắt sau khi gửi, hãy kiểm tra trạng thái
tài khoản trước khi tự tạo lại order để tránh mua trùng.

`Profile.money` và `Service.price` là `Decimal`, không phải `float`.

## Cấu hình

```python
from gmail94 import Gmail94Client, PollingConfig, RetryConfig

client = Gmail94Client(
    token="token-lấy-từ-biến-môi-trường",
    timeout=30.0,
    retry=RetryConfig(max_attempts=3, backoff_seconds=0.5),
    polling=PollingConfig(timeout=120.0, interval=3.0),
)
```

Có thể override `base_url` khi dùng mock server. `timeout` và `poll_interval` cũng có thể
truyền trực tiếp vào mỗi lần gọi `wait_for_otp()`.

## Xử lý lỗi

```python
from gmail94 import Gmail94APIError, Gmail94OTPTimeoutError

async def receive_otp(client):
    try:
        return await client.wait_for_otp(order_id="order-id", service="facebook")
    except Gmail94OTPTimeoutError as exc:
        print(f"Hết thời gian chờ order {exc.order_id}")
    except Gmail94APIError as exc:
        print(f"Gmail94 từ chối request: HTTP {exc.status_code}")
```

Các exception công khai:

- `Gmail94ValidationError`: input hoặc cấu hình sai trước khi gửi request.
- `Gmail94ConnectionError`: timeout, DNS, TLS hoặc lỗi kết nối sau các lần retry cho phép.
- `Gmail94APIError`: HTTP error hoặc response báo thất bại.
- `Gmail94ResponseError`: JSON hoặc cấu trúc response không đúng hợp đồng.
- `Gmail94OTPTimeoutError`: OTP chưa sẵn sàng trước deadline polling.

Transport che token khỏi log, exception và payload diagnostic. Tuy vậy, ứng dụng gọi SDK
vẫn phải bảo vệ biến môi trường, console output và hệ thống thu thập log của chính nó.

## Kiểm thử

```powershell
python -m pytest -q
python -m ruff check .
python -m mypy src/gmail94
python -m build
```

Integration smoke test chỉ đọc profile và services; nó không tạo order:

```powershell
$env:GMAIL94_RUN_INTEGRATION = "1"
$env:GMAIL94_TOKEN = "token-thật"
python -m pytest tests/integration/test_live_api.py -q
```

## Phạm vi chưa hỗ trợ

Mục “Mua Tài Khoản Email” trong collection Postman hiện không có URL, tham số hoặc response
mẫu. SDK không đoán endpoint này; tính năng sẽ được bổ sung sau khi Gmail94 công bố hợp đồng
API đầy đủ.

