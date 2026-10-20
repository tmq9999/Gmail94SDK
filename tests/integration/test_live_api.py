from __future__ import annotations

import os

import pytest

from gmail94 import Gmail94Client

TOKEN = os.environ.get("GMAIL94_TOKEN", "").strip()
RUN_LIVE = os.environ.get("GMAIL94_RUN_INTEGRATION") == "1" and bool(TOKEN)


@pytest.mark.integration
@pytest.mark.asyncio
@pytest.mark.skipif(
    not RUN_LIVE,
    reason="set GMAIL94_RUN_INTEGRATION=1 and GMAIL94_TOKEN to run live tests",
)
async def test_live_profile_and_services_are_readable() -> None:
    async with Gmail94Client(token=TOKEN) as client:
        profile = await client.get_profile()
        services = await client.list_services()

    assert profile.email
    assert services

