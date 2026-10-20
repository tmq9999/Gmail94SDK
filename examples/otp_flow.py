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

