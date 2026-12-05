#!/usr/bin/env python3
import argparse
import asyncio
import logging

from pydbxdriverack.connection import PA2Connection
from pydbxdriverack.device import PA2Device
from pydbxdriverack.discovery import async_discover_devices

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("afs_toggle")


async def toggle_afs(host: str, password: str):
    conn = PA2Connection(host, password=password)
    await conn.connect()
    device = PA2Device(conn)

    # 1. Get current status
    status = await device.async_get_afs_status()
    logger.info(f"Initial AFS State: {status}")

    # 2. Toggle status
    new_state = not status["enabled"]
    logger.info(f"Setting AFS to: {'ON' if new_state else 'OFF'}")
    await device.async_set_afs_enabled(new_state)

    # 3. Change mode
    new_mode = "Fixed" if status["mode"] == "Live" else "Live"
    logger.info(f"Setting AFS Mode to: {new_mode}")
    await device.async_set_afs_mode(new_mode)

    # 4. Verify
    final_status = await device.async_get_afs_status()
    logger.info(f"Final AFS State: {final_status}")

    await conn.disconnect()


async def main():
    parser = argparse.ArgumentParser(description="Test PA2 driver library.")
    parser.add_argument("--host", help="Fixed IP address of the DriveRack PA2")
    parser.add_argument("--password", default="administrator", help="Device password")
    args = parser.parse_args()

    target_host = args.host
    if not target_host:
        logger.info("No host provided, starting discovery...")
        ips = await async_discover_devices(timeout=5)
        if not ips:
            logger.error("No device found.")
            return
        target_host = ips[0]
        logger.info(f"Discovered: {target_host}")

    await toggle_afs(target_host, args.password)


if __name__ == "__main__":
    asyncio.run(main())
