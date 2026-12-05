"""Protocol routing tests, using line formats captured from a real PA2."""

import asyncio

import pytest

from pydbxdriverack.connection import (
    PA2Connection,
    PA2DeviceError,
    PA2TimeoutError,
)
from pydbxdriverack.device import PA2Device, parse_bool


class FakeWriter:
    def __init__(self):
        self.sent: list[str] = []

    def write(self, data: bytes):
        self.sent.append(data.decode())

    async def drain(self):
        pass

    def is_closing(self) -> bool:
        return False

    def close(self):
        pass

    async def wait_closed(self):
        pass


def make_conn(timeout: float = 1.0) -> PA2Connection:
    conn = PA2Connection("127.0.0.1", request_timeout=timeout)
    conn._online = True
    conn._writer = FakeWriter()
    return conn


async def answer(conn: PA2Connection, line: str):
    await asyncio.sleep(0)
    conn._handle_line(line)


@pytest.mark.asyncio
async def test_reply_without_trailing_backslash_resolves_request():
    # Client sends "...\CurrentPreset\", the real PA2 answers "...\CurrentPreset"
    conn = make_conn()
    task = asyncio.create_task(conn.request("get", "\\\\Storage\\Presets\\SV\\CurrentPreset\\"))
    await answer(conn, 'get "\\\\Storage\\Presets\\SV\\CurrentPreset" "3"')
    assert await task == "3"
    assert conn._pending_requests == {}


@pytest.mark.asyncio
async def test_subscription_matches_regardless_of_trailing_backslash():
    conn = make_conn()
    seen = []
    conn.subscribe("\\\\Storage\\Presets\\SV\\CurrentPreset\\", seen.append)
    conn._handle_line('subr "\\\\Storage\\Presets\\SV\\CurrentPreset" "2"')
    assert seen == ["2"]


@pytest.mark.asyncio
async def test_concurrent_requests_on_same_path_both_resolve():
    conn = make_conn()
    path = "\\\\Preset\\Afs\\SV\\AFS"
    t1 = asyncio.create_task(conn.request("get", path))
    t2 = asyncio.create_task(conn.request("get", path))
    await answer(conn, f'get "{path}" "On"')
    await answer(conn, f'get "{path}" "Off"')
    assert await t1 == "On"
    assert await t2 == "Off"


@pytest.mark.asyncio
async def test_error_reply_raises_device_error():
    conn = make_conn()
    path = "\\\\Preset\\Mid Outputs Limiter\\SV\\ThresholdMeter\\"
    task = asyncio.create_task(conn.request("get", path))
    await answer(conn, f'error "{path}"')
    with pytest.raises(PA2DeviceError):
        await task


@pytest.mark.asyncio
async def test_request_times_out_and_cleans_up():
    conn = make_conn(timeout=0.05)
    with pytest.raises(PA2TimeoutError):
        await conn.request("get", "\\\\Storage\\Presets\\SV\\Name_37")
    assert conn._pending_requests == {}
    assert conn.is_online


@pytest.mark.asyncio
async def test_late_answer_after_timeout_does_not_break_routing():
    conn = make_conn(timeout=0.05)
    path = "\\\\Preset\\Afs\\SV\\AFS"
    with pytest.raises(PA2TimeoutError):
        await conn.request("get", path)
    conn._handle_line(f'get "{path}" "On"')  # late answer, nobody waiting
    task = asyncio.create_task(conn.request("get", path))
    await answer(conn, f'get "{path}" "Off"')
    assert await task == "Off"


@pytest.mark.asyncio
async def test_failing_callback_does_not_propagate():
    conn = make_conn()

    def boom(_):
        raise RuntimeError("consumer bug")

    seen = []
    conn.subscribe("\\\\X", boom)
    conn.subscribe("\\\\X", seen.append)
    conn._handle_line('subr "\\\\X" "1"')
    assert seen == ["1"]


def test_parse_bool_accepts_device_spellings():
    assert parse_bool("On") and parse_bool("1") and parse_bool("True")
    assert not parse_bool("Off") and not parse_bool("0") and not parse_bool(None)


@pytest.mark.asyncio
async def test_mute_state_reads_on_off():
    conn = make_conn()
    dev = PA2Device(conn)
    path = "\\\\Preset\\OutputGains\\SV\\HighLeftOutputMute"
    task = asyncio.create_task(dev.async_get_mute_state("High", "Left"))
    await answer(conn, f'get "{path}" "On"')
    assert await task is True


@pytest.mark.asyncio
async def test_update_info_returns_current_preset():
    conn = make_conn()
    dev = PA2Device(conn)
    replies = {
        "DeviceName": "My DriveRack",
        "Class_Name": "dbxDriveRackPA2",
        "Software_Version": "1.2.0.1",
        "NumBands": "3",
        "MonoSub": "0",
        "CurrentPreset": "4",
    }

    async def device():
        while True:
            await asyncio.sleep(0)
            for key in list(conn._pending_requests):
                name = key.rsplit("\\", 1)[-1]
                conn._handle_line(f'get "{key}" "{replies[name]}"')

    responder = asyncio.create_task(device())
    try:
        info = await dev.async_update_info()
    finally:
        responder.cancel()
    assert info["current_preset"] == 4
    assert info["num_bands"] == 3
    assert dev.active_bands == ["High", "Low", "Mid"]


@pytest.mark.asyncio
async def test_afs_monitor_reports_changes_only():
    conn = make_conn()
    dev = PA2Device(conn)
    events = []
    await dev.async_monitor_afs_filters(lambda b, f, a: events.append((b, f, a)))
    path = "\\\\Preset\\Afs\\SV\\Band_3_Frequency"
    conn._handle_line(f'subr "{path}" "-"')  # initial push on subscribe
    assert events == []
    conn._handle_line(f'subr "{path}" "2.5kHz"')
    conn._handle_line(f'subr "{path}" "2.5kHz"')
    conn._handle_line(f'subr "{path}" "-"')
    assert events == [(3, "2.5kHz", True), (3, "-", False)]

    # Re-running (reconnect) must not register duplicate callbacks
    await dev.async_monitor_afs_filters(lambda b, f, a: events.append((b, f, a)))
    conn._handle_line(f'subr "{path}" "1kHz"')
    assert events[-1] == (3, "1kHz", True) and len(events) == 3


@pytest.mark.asyncio
async def test_subscribe_state_tracks_pushes_and_notifies():
    conn = make_conn()
    dev = PA2Device(conn)
    calls = []
    remove = dev.add_listener(lambda: calls.append(1))

    await dev.async_subscribe_state()
    sent = "".join(conn._writer.sent)
    assert r'sub "\\Storage\Presets\SV\CurrentPreset"' in sent
    assert r'sub "\\Preset\OutputGains\SV\HighLeftOutputMute"' in sent

    # Lines as the real PA2 sends them right after "sub"
    conn._handle_line(r'subr "\\Storage\Presets\SV\CurrentPreset" "2"')
    conn._handle_line(r'subr "\\Preset\OutputGains\SV\HighLeftOutputMute" "On"')
    conn._handle_line(r'subr "\\Preset\Afs\SV\AFS" "On"')
    conn._handle_line(r'subr "\\Preset\Afs\SV\FilterMode" "Live"')
    conn._handle_line(r'subr "\\Preset\Crossover\AT\NumBands" "3"')
    assert dev.current_preset == 2
    assert dev.mutes["High"]["Left"] is True
    assert dev.afs_enabled is True and dev.afs_mode == "Live"
    assert dev.num_bands == 3
    assert len(calls) == 5

    # Same value again: no notification
    conn._handle_line(r'subr "\\Preset\Afs\SV\AFS" "On"')
    assert len(calls) == 5

    remove()
    conn._handle_line(r'subr "\\Preset\Afs\SV\AFS" "Off"')
    assert len(calls) == 5 and dev.afs_enabled is False


@pytest.mark.asyncio
async def test_poll_meters_raises_when_device_stops_answering():
    """A PA2 switched off sends no FIN: the timeout must surface, not become "error"."""
    conn = make_conn(timeout=0.05)
    dev = PA2Device(conn)
    with pytest.raises(PA2TimeoutError):
        await dev.async_poll_meters()


@pytest.mark.asyncio
async def test_poll_meters_tolerates_error_for_unused_band():
    conn = make_conn()
    dev = PA2Device(conn)

    async def device():
        while True:
            await asyncio.sleep(0)
            for key in list(conn._pending_requests):
                if "Limiter" in key:
                    conn._handle_line(f'error "{key}"')
                else:
                    conn._handle_line(f'get "{key}" "0"')

    responder = asyncio.create_task(device())
    try:
        meters = await dev.async_poll_meters()
    finally:
        responder.cancel()
    assert meters["limiter"]["High"] == {"triggered": False, "raw_value": "error"}
