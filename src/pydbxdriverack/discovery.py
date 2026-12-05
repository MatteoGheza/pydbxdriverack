"""UDP Discovery protocol for DBX DriveRack PA2."""

import asyncio
import logging
from collections.abc import Callable

from .const import PORT

_LOGGER = logging.getLogger(__name__)


class PA2DiscoveryProtocol(asyncio.DatagramProtocol):
    """Protocol to listen for DriveRack discovery broadcasts."""

    def __init__(self, on_device_found: Callable):
        self.on_device_found = on_device_found

    def connection_made(self, transport):
        self.transport = transport

    def datagram_received(self, data, addr):
        msg = data.decode("utf-8", errors="ignore").strip()
        # Ensure it identifies as dbxDriveRackPA2
        if (
            'get "\\\\Node\\AT\\Class_Name" "dbxDriveRackPA2"' in msg
            or 'get "\\Node\\AT\\Class_Name" "dbxDriveRackPA2"' in msg
        ):
            self.on_device_found(addr[0])


async def async_discover_devices(timeout: int = 3) -> list[str]:
    """Broadcast UDP packets and return a list of discovered IPs."""
    loop = asyncio.get_running_loop()
    discovered_ips = set()

    def _on_found(ip: str):
        discovered_ips.add(ip)

    # Setup the UDP listener/broadcaster
    transport, protocol = await loop.create_datagram_endpoint(
        lambda: PA2DiscoveryProtocol(_on_found), local_addr=("0.0.0.0", 0), allow_broadcast=True
    )

    try:
        # Fire the required UDP probes to the PA2 port
        queries = [
            b"delay 100\n",
            b"get \\Node\\AT\\Class_Name\n",
            b"get \\Node\\AT\\Instance_Name\n",
            b"get \\Node\\AT\\Software_Version\n",
        ]

        for q in queries:
            transport.sendto(q, ("<broadcast>", PORT))

        # Wait for devices to reply
        await asyncio.sleep(timeout)
    finally:
        transport.close()

    return list(discovered_ips)
