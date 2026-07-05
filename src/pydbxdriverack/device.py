"""Data models for interacting with the PA2 Device."""

from typing import Any, Callable, Optional

from .connection import PA2Connection, PA2ConnectionError
from .const import (
    CHANNELS,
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
    VAL_FALSE,
    VAL_OFF,
    VAL_ON,
    VAL_TRUE,
)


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

        # Live State
        self.current_preset: Optional[int] = None

        # Expose subscriptions to allow HA to hook into state pushes
        self._conn.subscribe(PATH_CURRENT_PRESET, self._handle_preset_change)

    async def async_update_info(self):
        """Fetch base hardware info and topology. Call this once after connecting."""
        self.device_name = str(await self._conn.request("get", PATH_DEVICE_NAME))
        self.class_name = str(await self._conn.request("get", PATH_CLASS_NAME))
        self.software_version = str(await self._conn.request("get", PATH_SOFTWARE_VER))

        try:
            self.num_bands = int(str(await self._conn.request("get", PATH_NUM_BANDS)))
        except Exception:
            pass

        try:
            mono_str = await self._conn.request("get", PATH_MONO_SUB)
            self.mono_sub = mono_str == VAL_TRUE
        except Exception:
            pass

        # Ensure we subscribe to current preset changes
        await self._conn.send_sub(PATH_CURRENT_PRESET)

    def _handle_preset_change(self, value: str):
        """Internal callback for when the preset changes live."""
        if value and value.isdigit():
            self.current_preset = int(value)

    # --- PRESETS ---

    async def async_get_preset_names(self, max_slots: int = 50) -> dict[int, str]:
        """Discover preset names by querying slot sequences until an error."""
        presets: dict[int, str] = {}
        for slot in range(1, max_slots + 1):
            try:
                name = str(await self._conn.request("get", f"{PATH_PRESET_NAME_PREFIX}{slot}"))
                if name:
                    presets[slot] = name
            except Exception:
                # Reached end of preset list
                break
        return presets

    async def async_recall_preset(self, slot: int):
        """Recall a preset and wait for confirmation."""
        await self._conn.request("set", PATH_RECALL_PRESET, str(slot), False)

    # --- MUTES ---

    async def async_set_mute(self, band: str, channel: str, is_muted: bool):
        """Mute or unmute a specific band/channel.
        band: 'Low', 'Mid', 'High'
        channel: 'Left', 'Right'
        """
        val = VAL_TRUE if is_muted else VAL_FALSE
        path = rf"\\Preset\OutputGains\SV\{band}{channel}OutputMute"
        await self._conn.request("set", path, val)

    async def async_unmute_all(self):
        """Unmute all configured output bands."""
        bands_to_unmute = ["High", "Low"]
        if self.num_bands == 3 or (self.num_bands == 2 and self.mono_sub):
            bands_to_unmute.append("Mid")

        for band in bands_to_unmute:
            for channel in CHANNELS:
                path = rf"\\Preset\OutputGains\SV\{band}{channel}OutputMute"
                await self._conn.request("set", path, VAL_FALSE)

    async def async_get_mute_state(self, band: str, channel: str) -> bool:
        """Poll the current mute state of a band/channel."""
        path = rf"\\Preset\OutputGains\SV\{band}{channel}OutputMute"
        resp = await self._conn.request("get", path)
        return bool(resp == VAL_ON)

    # --- ADVANCED FEEDBACK SUPPRESSION (AFS) ---

    async def async_get_afs_status(self) -> dict:
        """Fetch current AFS status and mode."""
        enabled = await self._conn.request("get", PATH_AFS_ENABLE)
        mode = await self._conn.request("get", PATH_AFS_MODE)
        return {"enabled": enabled == VAL_ON, "mode": mode}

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
        """
        for i in range(1, 13):
            # The exact path the device uses for the frequency parameter
            path = rf"\\Preset\Afs\SV\Band_{i}_Frequency"

            # We use a factory function to properly bind the loop variable 'i'
            def create_cb(band_idx):
                def cb(val):
                    # If the value is "-", the filter has been cleared
                    active = val != "-"
                    callback(band_idx, val, active)

                return cb

            # Register the callback in the connection router
            self._conn.subscribe(path, create_cb(i))

            # Subscribe to the path so the device knows to push updates to us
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
        """Fire asyncget requests for all relevant meters to poll current status."""
        paths = [
            self._meter_path("input", channel="Left"),
            self._meter_path("input", channel="Right"),
            self._meter_path("clip", channel="Left"),
            self._meter_path("clip", channel="Right"),
        ]

        active_bands = ["High", "Low"]
        if self.num_bands == 3 or (self.num_bands == 2 and self.mono_sub):
            active_bands.append("Mid")

        for band in active_bands:
            paths.append(self._meter_path("limiter", band=band))
            for channel in CHANNELS:
                paths.append(self._meter_path("output", band=band, channel=channel))

        # Because we poll continuously in HA, we just send asyncget.
        # State drops into the read_loop. To capture them cleanly in this function,
        # you can temporarily hook futures or just use the device subscriptions.
        # Below is a quick sync-wrapper pattern to fetch all at once.

        results: dict[str, str] = {}
        for path in paths:
            try:
                # We use synchronous 'get' here for a reliable API return format.
                # In a high-speed HA UI, you would bind callbacks to connection.subscribe
                # and use connection.send_asyncget(path).
                results[path] = str(await self._conn.request("get", path))
            except PA2ConnectionError:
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
            data["input"][ch]["clip"] = (
                raw_data.get(self._meter_path("clip", channel=ch)) == VAL_TRUE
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
                "triggered": lim_val != "Under" and lim_val is not None,
                "raw_value": lim_val,
            }

        return data
