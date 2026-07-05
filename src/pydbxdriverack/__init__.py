import importlib.metadata

from .connection import PA2AuthError, PA2Connection, PA2ConnectionError
from .device import PA2Device
from .discovery import async_discover_devices

try:
    __version__ = importlib.metadata.version("pydbxdriverack")
except importlib.metadata.PackageNotFoundError:
    __version__ = "0.0.1"

__all__ = [
    "PA2Connection",
    "PA2ConnectionError",
    "PA2AuthError",
    "PA2Device",
    "async_discover_devices",
    "__version__",
]
