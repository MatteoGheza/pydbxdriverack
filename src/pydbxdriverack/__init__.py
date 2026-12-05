"""Asyncio client for the dbx DriveRack PA2."""

import importlib.metadata

from .connection import (
    PA2AuthError,
    PA2Connection,
    PA2ConnectionError,
    PA2DeviceError,
    PA2TimeoutError,
)
from .device import PA2Device
from .discovery import async_discover_devices

try:
    __version__ = importlib.metadata.version("pydbxdriverack")
except importlib.metadata.PackageNotFoundError:
    __version__ = "0.0.0"

__all__ = [
    "PA2AuthError",
    "PA2Connection",
    "PA2ConnectionError",
    "PA2Device",
    "PA2DeviceError",
    "PA2TimeoutError",
    "__version__",
    "async_discover_devices",
]
