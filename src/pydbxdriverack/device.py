"""Data models for interacting with the PA2 Device."""

from collections.abc import Callable
from typing import Any

from .connection import PA2Connection, PA2DeviceError
from .const import (
    BANDS,
    CHANNELS,
    MAX_PRESET_SLOTS,
    PATH_AFS_ENABLE,
    PATH_AFS_MODE,
    PATH_CLASS_NAME,
    PATH_CURRENT_PRESET,
    PATH_DEVICE_NAME,
    PATH_MONO_SUB,
    PATH_NUM_BANDS,
    PATH_PRESET_NAME_PREFIX,
    PATH_RECALL_PRESET,
    PATH_SOFTWARE_VER,
    TRUTHY_VALUES,
    VAL_FALSE,
    VAL_OFF,
    VAL_ON,
    VAL_TRUE,
)

AFS_CLEARED = "-"


def parse_bool(value: Any) -> bool:
    """Parse a device boolean ("On"/"Off", "1"/"0", "True"/"False")."""
    return str(value).strip().lower() in TRUTHY_VALUES


def parse_preset(value: Any) -> int | None:
    """Parse a preset slot number, returning None if it is not a number."""
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


class PA2Device:
    """Class that represents the dbx DriveRack PA2 data and state."""

    def __init__(self, connection: PA2Connection):
        """Initialize the device API."""
        self._conn = connection

        # Hardware Info
        self.device_name: str = "Unknown"
        self.class_name: str = "Unknown"
        self.software_version: str = "Unknown"

        # Topology
        self.num_bands: int = 2
        self.mono_sub: bool = False

        # Live State (kept current by device pushes, see async_subscribe_state)
        self.current_preset: int | None = None
        self.mutes: dict[str, dict[str, bool]] = {
            band: dict.fromkeys(CHANNELS, False) for band in BANDS
        }
        self.afs_enabled: bool | None = None
        self.afs_mode: str | None = None

        # AFS monitor state: band -> last value seen, plus the callbacks we
        # registered so a re-run (e.g. after reconnect) does not stack duplicates.
        self._afs_last: dict[int, str] = {}
        self._afs_callbacks: dict[str, Callable] = {}

        self._listeners: list[Callable[[], None]] = []
        # path -> handler for every pushed value we track
        self._state_handlers: dict[str, Callable[[str], None]] = {
            PATH_CURRENT_PRESET: self._handle_preset_change,
            PATH_NUM_BANDS: self._handle_num_bands,
            PATH_MONO_SUB: self._handle_mono_sub,
            PATH_AFS_ENABLE: self._handle_afs_enable,
            PATH_AFS_MODE: self._handle_afs_mode,
        }
        for band in BANDS:
            for channel in CHANNELS:
                self._state_handlers[self._mute_path(band, channel)] = self._make_mute_handler(
                    band, channel
                )
        for path, handler in self._state_handlers.items():
            self._conn.subscribe(path, handler)

    # --- PUSHED STATE ---

    def add_listener(self, listener: Callable[[], None]) -> Callable[[], None]:
        """Call ``listener`` whenever a pushed value changes. Returns a remove function."""
        self._listeners.append(listener)

        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    async def async_subscribe_state(self) -> None:
        """Ask the device to push preset, topology, mute and AFS changes.

        The PA2 answers every ``sub`` with the current value, so after this call
        the attributes are populated without polling. Call it again after a
        reconnect: subscriptions do not survive a new TCP session.
        """
        for path in self._state_handlers:
            await self._conn.send_sub(path)

    def _make_mute_handler(self, band: str, channel: str) -> Callable[[str], None]:
        def handler(value: str) -> None:
            muted = parse_bool(value)
            if self.mutes[band][channel] != muted:
                self.mutes[band][channel] = muted
                self._notify()

        return handler

    def _handle_num_bands(self, value: str) -> None:
        bands = parse_preset(value)
        if bands is not None and bands != self.num_bands:
            self.num_bands = bands
            self._notify()

    def _handle_mono_sub(self, value: str) -> None:
        mono = parse_bool(value)
        if mono != self.mono_sub:
            self.mono_sub = mono
            self._notify()

    def _handle_afs_enable(self, value: str) -> None:
        enabled = parse_bool(value)
        if enabled != self.afs_enabled:
            self.afs_enabled = enabled
            self._notify()

    def _handle_afs_mode(self, value: str) -> None:
        if value and value != self.afs_mode:
            self.afs_mode = value
            self._notify()

    @property
    def active_bands(self) -> list[str]:
        """Output bands present in the current preset's crossover topology."""
        bands = ["High", "Low"]
        if self.num_bands == 3 or (self.num_bands == 2 and self.mono_sub):
            bands.append("Mid")
        return bands

    def as_dict(self) -> dict[str, Any]:
        """Snapshot of the hardware info and live state."""
        return {
            "device_name": self.device_name,
            "class_name": self.class_name,
            "software_version": self.software_version,
            "num_bands": self.num_bands,
            "mono_sub": self.mono_sub,
            "current_preset": self.current_preset,
            "afs_enabled": self.afs_enabled,
            "afs_mode": self.afs_mode,
            "mutes": {band: dict(channels) for band, channels in self.mutes.items()},
        }

    async def async_update_info(self) -> dict[str, Any]:
        """Fetch hardware info, topology and current preset.

        Call this after connecting and after a preset change (the band topology
        depends on the preset). Returns the same data as :meth:`as_dict`.
        """
        self.device_name = str(await self._conn.request("get", PATH_DEVICE_NAME))
        self.class_name = str(await self._conn.request("get", PATH_CLASS_NAME))
        self.software_version = str(await self._conn.request("get", PATH_SOFTWARE_VER))

        try:
            self.num_bands = int(str(await self._conn.request("get", PATH_NUM_BANDS)))
        except (PA2DeviceError, ValueError):
            pass

        try:
            self.mono_sub = parse_bool(await self._conn.request("get", PATH_MONO_SUB))
        except PA2DeviceError:
            pass

        # Ensure we subscribe to current preset changes
        await self._conn.send_sub(PATH_CURRENT_PRESET)
        await self.async_get_current_preset()

        return self.as_dict()

    def _handle_preset_change(self, value: str) -> None:
        """Internal callback for when the preset changes live."""
        preset = parse_preset(value)
        if preset is not None and preset != self.current_preset:
            self.current_preset = preset
            self._notify()

    # --- PRESETS ---

    async def async_get_current_preset(self) -> int | None:
        """Read the active preset slot from the device.

        Falls back to the last value pushed by the device (subr) if the device
        answers with an error or a non-numeric value. Timeouts and connection
        errors are raised.
        """
        try:
            preset = parse_preset(await self._conn.request("get", PATH_CURRENT_PRESET))
        except PA2DeviceError:
            preset = None
        if preset is not None:
            self.current_preset = preset
        return self.current_preset

    async def async_get_preset_names(self, max_slots: int = MAX_PRESET_SLOTS) -> dict[int, str]:
        """Read preset names for slots 1..max_slots, stopping at the first error."""
        presets: dict[int, str] = {}
        for slot in range(1, max_slots + 1):
            try:
                name = str(await self._conn.request("get", f"{PATH_PRESET_NAME_PREFIX}{slot}"))
            except PA2DeviceError:
                # Reached end of preset list
                break
            if name:
                presets[slot] = name
        return presets

    async def async_recall_preset(self, slot: int):
        """Recall a preset. The new preset is reported via the CurrentPreset push."""
        await self._conn.request("set", PATH_RECALL_PRESET, str(slot), False)

    # --- MUTES ---

    @staticmethod
    def _mute_path(band: str, channel: str) -> str:
        return rf"\\Preset\OutputGains\SV\{band}{channel}OutputMute"

    async def async_set_mute(self, band: str, channel: str, is_muted: bool):
        """Mute or unmute a specific band/channel.
        band: 'Low', 'Mid', 'High'
        channel: 'Left', 'Right'
        """
        val = VAL_TRUE if is_muted else VAL_FALSE
        await self._conn.request("set", self._mute_path(band, channel), val)

    async def _async_set_all_mutes(self, is_muted: bool):
        for band in self.active_bands:
            for channel in CHANNELS:
                await self.async_set_mute(band, channel, is_muted)

    async def async_mute_all(self):
        """Mute all configured output bands."""
        await self._async_set_all_mutes(True)

    async def async_unmute_all(self):
        """Unmute all configured output bands."""
        await self._async_set_all_mutes(False)

    async def async_get_mute_state(self, band: str, channel: str) -> bool:
        """Poll the current mute state of a band/channel.

        The PA2 answers "On"/"Off" even though it accepts "1"/"0" on set.
        """
        return parse_bool(await self._conn.request("get", self._mute_path(band, channel)))

    # --- ADVANCED FEEDBACK SUPPRESSION (AFS) ---

    async def async_get_afs_status(self) -> dict:
        """Fetch current AFS status and mode."""
        enabled = await self._conn.request("get", PATH_AFS_ENABLE)
        mode = await self._conn.request("get", PATH_AFS_MODE)
        return {"enabled": parse_bool(enabled), "mode": mode}

    async def async_set_afs_enabled(self, enabled: bool):
        """Enable or disable AFS."""
        val = VAL_ON if enabled else VAL_OFF
        await self._conn.request("set", PATH_AFS_ENABLE, val)

    async def async_set_afs_mode(self, mode: str):
        """Set AFS mode: 'Live' or 'Fixed'."""
        if mode not in ["Live", "Fixed"]:
            raise ValueError("Mode must be 'Live' or 'Fixed'")
        await self._conn.request("set", PATH_AFS_MODE, mode)

    async def async_monitor_afs_filters(self, callback: Callable):
        """
        Listen for live AFS filter allocations (Larsen effect).
        Callback signature: func(band_index: int, frequency: str, active: bool)

        The callback fires only when a band's value changes. On subscribe the
        PA2 pushes "-" for every free filter; those are not reported as
        "cleared" events. Safe to call again after a reconnect.
        """
        for path, cb in self._afs_callbacks.items():
            self._conn.unsubscribe(path, cb)
        self._afs_callbacks.clear()

        def create_cb(band_idx: int):
            def cb(val: str):
                val = (val or AFS_CLEARED).strip() or AFS_CLEARED
                previous = self._afs_last.get(band_idx, AFS_CLEARED)
                self._afs_last[band_idx] = val
                if val == previous:
                    return
                callback(band_idx, val, val != AFS_CLEARED)

            return cb

        for i in range(1, 13):
            path = rf"\\Preset\Afs\SV\Band_{i}_Frequency"
            cb = create_cb(i)
            self._afs_callbacks[path] = cb
            self._conn.subscribe(path, cb)
            await self._conn.send_sub(path)

    # --- METERS & LIMITERS ---

    def _meter_path(self, type_: str, band: str = "", channel: str = "") -> str:
        if type_ == "input":
            return rf"\\Preset\InputMeters\SV\{channel}Input" + "\\"
        if type_ == "output":
            return rf"\\Preset\OutputMeters\SV\{band}{channel}Output" + "\\"
        if type_ == "clip":
            return rf"\\Preset\InputMeters\SV\{channel}InputClip" + "\\"
        if type_ == "limiter":
            return rf"\\Preset\{band} Outputs Limiter\SV\ThresholdMeter" + "\\"
        return ""

    async def async_poll_meters(self) -> dict[str, dict[str, Any]]:
        """Read input, output and limiter meters for the active bands."""
        paths = [
            self._meter_path("input", channel="Left"),
            self._meter_path("input", channel="Right"),
            self._meter_path("clip", channel="Left"),
            self._meter_path("clip", channel="Right"),
        ]

        active_bands = self.active_bands
        for band in active_bands:
            paths.append(self._meter_path("limiter", band=band))
            for channel in CHANNELS:
                paths.append(self._meter_path("output", band=band, channel=channel))

        results: dict[str, str] = {}
        for path in paths:
            try:
                results[path] = str(await self._conn.request("get", path))
            except PA2DeviceError:
                # Normal for meters of a band the active preset does not use.
                # Timeouts and connection errors propagate: the device is gone.
                results[path] = "error"

        return self._parse_meter_results(results, active_bands)

    def _parse_meter_results(
        self, raw_data: dict[str, str], active_bands: list[str]
    ) -> dict[str, dict[str, Any]]:
        """Organize flat path strings into a readable dict."""
        data: dict[str, dict[str, Any]] = {
            "input": {
                "Left": {"level": None, "clip": False},
                "Right": {"level": None, "clip": False},
            },
            "output": {},
            "limiter": {},
        }

        # Populate input meters
        for ch in CHANNELS:
            data["input"][ch]["level"] = raw_data.get(self._meter_path("input", channel=ch))
            data["input"][ch]["clip"] = parse_bool(
                raw_data.get(self._meter_path("clip", channel=ch))
            )

        # Populate output meters and limiters
        for band in active_bands:
            data["output"][band] = {}
            for ch in CHANNELS:
                data["output"][band][ch] = raw_data.get(
                    self._meter_path("output", band=band, channel=ch)
                )

            lim_val = raw_data.get(self._meter_path("limiter", band=band))
            data["limiter"][band] = {
                "triggered": lim_val not in (None, "Under", "error"),
                "raw_value": lim_val,
            }

        return data
