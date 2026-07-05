#!/usr/bin/env python3
import argparse
import asyncio
import logging

from pydbxdriverack.connection import PA2Connection
from pydbxdriverack.device import PA2Device
from pydbxdriverack.discovery import async_discover_devices

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("larsen_monitor")


def on_larsen_detected(band: int, freq: str, active: bool):
    """Callback fired whenever the PA2 allocates or clears an AFS filter."""
    if active:
        print(f"🚨 LARSEN DETECTED! AFS deployed Band {band} at {freq}!")
    else:
        print(f"♻️ AFS Band {band} cleared/reset.")


async def run_monitor(host: str):
    conn = PA2Connection(host, password="administrator")
    await conn.connect()

    device = PA2Device(conn)
    await device.async_update_info()

    logger.info(f"Connected to {device.device_name}. Listening for feedback...")
    print("🎤 Make some noise and cause some feedback to test! (Press Ctrl+C to exit)")

    # Hook up our callback function
    await device.async_monitor_afs_filters(on_larsen_detected)

    try:
        # Keep the script alive while the background read_loop processes data
        while True:
            await asyncio.sleep(1)
    except KeyboardInterrupt:
        logger.info("Stopping monitor...")
    finally:
        await conn.disconnect()


async def main():
    parser = argparse.ArgumentParser(description="Monitor PA2 for Larsen/Feedback.")
    parser.add_argument("--host", help="Fixed IP address of the DriveRack PA2")
    args = parser.parse_args()

    target_host = args.host
    if not target_host:
        ips = await async_discover_devices(timeout=3)
        if not ips:
            logger.error("No device found.")
            return
        target_host = ips[0]

    await run_monitor(target_host)


if __name__ == "__main__":
    asyncio.run(main())
