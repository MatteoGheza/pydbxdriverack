import asyncio
from collections import deque

import pytest

from pydbxdriverack.connection import PA2Connection, PA2ConnectionError


class DummyWriter:
    def __init__(self, closing: bool = False):
        self._closing = closing

    def is_closing(self) -> bool:
        return self._closing


@pytest.mark.asyncio
async def test_request_raises_when_device_is_offline():
    conn = PA2Connection("127.0.0.1")

    with pytest.raises(PA2ConnectionError, match="Device is offline"):
        await conn.request("get", "\\\\Path")


@pytest.mark.asyncio
async def test_disconnect_fails_pending_requests():
    conn = PA2Connection("127.0.0.1")

    future = asyncio.get_running_loop().create_future()
    conn._pending_requests["\\\\Path"] = deque([future])

    await conn.disconnect()

    assert future.done()
    with pytest.raises(PA2ConnectionError, match="Device is offline"):
        future.result()


@pytest.mark.asyncio
async def test_online_state_requires_open_writer():
    conn = PA2Connection("127.0.0.1")
    conn._online = True
    conn._writer = DummyWriter(closing=True)

    assert conn.is_online is False

    with pytest.raises(PA2ConnectionError, match="Device is offline"):
        await conn.send_sub("\\\\Preset")
