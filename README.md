# pydbxdriverack

[![Tests](https://github.com/MatteoGheza/pydbxdriverack/actions/workflows/tests.yml/badge.svg)](https://github.com/MatteoGheza/pydbxdriverack/actions/workflows/tests.yml)
[![PyPI](https://img.shields.io/pypi/v/pydbxdriverack)](https://pypi.org/project/pydbxdriverack/)
[![License: GPL-3.0](https://img.shields.io/badge/license-GPL--3.0-blue)](LICENSE)

Asyncio library for controlling a **dbx DriveRack PA2** over Ethernet. It talks
the same text protocol as the official PA2 Control app (TCP port 19272) and has
no dependencies outside the standard library.

It was written for the [Home Assistant integration](https://github.com/MatteoGheza/homeassistant_dbx_driverack),
but it works fine on its own.

## What it can do

- Find PA2 units on the LAN (UDP broadcast)
- Read device name, firmware and crossover topology (2/3 bands, mono sub)
- List the 36 preset slots, read the active one, recall a preset
- Mute/unmute each output (High, Mid, Low × Left, Right)
- Turn AFS on and off, switch between Live and Fixed mode
- Get a callback when AFS places or releases a feedback filter
- Read input levels, input clip and limiter state (Under, Knee, Over)

Mutes, AFS, the active preset and the topology are **pushed** by the device
after a `sub`, so you don't need to poll them. Only the meters need polling.

Only the PA2 has been tested. Other DriveRack models use similar paths but
are not supported.

## Install

```bash
pip install pydbxdriverack
```

Python 3.11 or newer.

## Example

```python
import asyncio

from pydbxdriverack import PA2Connection, PA2Device, async_discover_devices


async def main() -> None:
    hosts = await async_discover_devices(timeout=3)
    if not hosts:
        print("No PA2 found")
        return

    conn = PA2Connection(hosts[0], password="administrator")
    await conn.connect()
    try:
        pa2 = PA2Device(conn)
        await pa2.async_update_info()
        await pa2.async_subscribe_state()

        presets = await pa2.async_get_preset_names()
        print(pa2.device_name, pa2.software_version)
        print("Active preset:", presets.get(pa2.current_preset))

        pa2.add_listener(lambda: print("Mutes now:", pa2.mutes))
        await pa2.async_set_mute("Low", "Left", True)
        await asyncio.sleep(1)
    finally:
        await conn.disconnect()


asyncio.run(main())
```

The [`examples/`](examples) folder has small scripts for a mute cycle, AFS
toggling, level monitoring and feedback detection. Each one accepts
`--host` and `--password`, and runs discovery if `--host` is missing.

## API overview

`PA2Connection(host, password="administrator", request_timeout=5.0)`

| Method | |
|---|---|
| `connect()` / `disconnect()` | Open/close the TCP session and log in |
| `is_online` | `True` while the socket is up |
| `request(verb, path, value=None)` | Low-level `get`/`set`, returns the value echoed by the device |
| `subscribe(path, callback)` / `send_sub(path)` | Low-level push subscription |

`PA2Device(connection)`

| Method / attribute | |
|---|---|
| `async_update_info()` | Name, firmware, topology, current preset. Returns a dict |
| `async_subscribe_state()` | Ask for pushes of preset, topology, mutes and AFS. Call again after reconnecting |
| `add_listener(cb)` | `cb()` runs when a pushed value changes. Returns a function that removes it |
| `current_preset`, `mutes`, `afs_enabled`, `afs_mode`, `num_bands`, `mono_sub`, `active_bands` | Live state |
| `async_get_preset_names()` | `{slot: name}` for slots 1–36 |
| `async_recall_preset(slot)` | Load a preset |
| `async_set_mute(band, channel, muted)`, `async_mute_all()`, `async_unmute_all()` | Output mutes |
| `async_set_afs_enabled(bool)`, `async_set_afs_mode("Live" \| "Fixed")` | AFS |
| `async_monitor_afs_filters(cb)` | `cb(band, frequency, active)` when an AFS filter changes |
| `async_poll_meters()` | Input levels, clip, limiter state of the active bands |

Errors are all subclasses of `PA2ConnectionError`: `PA2AuthError` (wrong
password), `PA2TimeoutError` (no answer within `request_timeout`) and
`PA2DeviceError` (the device answered `error`, for example for a band that the
current preset doesn't have).

## Protocol notes

These are things learned from packet captures of the real unit that the
library handles for you. They are written down here in case you need to talk
to the PA2 by hand.

- Paths look like `\\Preset\OutputGains\SV\HighLeftOutputMute`. Clients add a
  trailing `\`, and the PA2 drops it in its replies.
- Booleans are written as `1`/`0` but read back as `On`/`Off`.
- `sub` makes the device push the current value right away, then push every
  change. Subscriptions belong to the TCP session.
- Paths for a band that the active preset doesn't use answer `error`.
- When the unit is switched off, no FIN arrives on the socket. You only find
  out from the request timeout.

## Development

```bash
uv sync
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy src
```

`pre-commit install` runs the same checks before each commit.

Releases are published to PyPI from GitHub Actions when a GitHub release is
created (trusted publishing, no tokens stored in the repository).

## AI assistance disclosure

Parts of this project were developed with the assistance of AI tools, used to:

- co-author and refine parts of the library code;
- help parse and structure raw data during the reverse-engineering of the protocol;
- turn early prototypes into a packaged library;
- generate test suites and draft documentation.

Architectural decisions, hardware testing, protocol verification and final
code review were done by the author.

## License

GPL-3.0-only. dbx and DriveRack are trademarks of HARMAN International; this
project is not affiliated with or endorsed by them.
