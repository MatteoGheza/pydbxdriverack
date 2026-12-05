# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [0.2.0] - unreleased

Tested against packet captures of a real PA2 and against the emulator.

### Added

- `PA2Device.async_subscribe_state()` and `add_listener()`: preset, topology,
  mutes and AFS state are now kept up to date by device pushes.
- `PA2Device.async_get_current_preset()`, `async_mute_all()`, `as_dict()`,
  `active_bands`.
- `PA2TimeoutError` and `PA2DeviceError` (both subclasses of `PA2ConnectionError`).
- `request_timeout` argument on `PA2Connection` (default 5 s); `connect()` and
  login also time out.
- `PA2Connection.unsubscribe()`.
- `py.typed` marker, LICENSE file, examples folder, CI workflow.

### Changed

- `async_update_info()` returns a dict with the device info, including
  `current_preset`. It used to return `None`.
- `async_get_preset_names()` reads slots 1–36 (the PA2 has 36), not 50.
- `async_monitor_afs_filters()` only calls back when a band changes, so the
  initial `-` pushed for every free filter no longer looks like 12 "cleared"
  events. Calling it again after a reconnect does not register duplicates.
- A dropped connection is logged at debug level instead of error.
- Only `error` replies from the device are tolerated while reading info,
  presets and meters. Timeouts are raised, so a PA2 that was switched off
  (no FIN on the socket) is detected after one request timeout instead of
  returning a full set of `"error"` meters.
- Python 3.11+ is required.

### Fixed

- Replies and pushes from the real PA2 omit the trailing backslash of the
  path. Subscriptions used exact matching and never fired for those paths.
- Mute state: the PA2 accepts `1`/`0` but reports `On`/`Off`. Both are now
  understood everywhere a boolean is read.
- A request the device never answered blocked forever.
- Two concurrent requests on the same path overwrote each other, and one of
  them never completed.
- An answer arriving after its request was cancelled, or an exception in a
  subscription callback, took the whole connection offline.
- Errors after recalling a preset with `wait_for_response=False` were left in
  a future nobody awaited.

## [0.1.0]

First release.
