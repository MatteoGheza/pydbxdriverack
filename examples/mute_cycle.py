#!/usr/bin/env python3
import argparse
import asyncio
import logging

from pydbxdriverack.connection import PA2Connection
from pydbxdriverack.device import PA2Device
from pydbxdriverack.discovery import async_discover_devices

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("mute_cycle")


async def run_cycle(host: str, password: str):
    # 1. Connect and Authenticate
    conn = PA2Connection(host, password=password)
    await conn.connect()

    device = PA2Device(conn)
    await device.async_update_info()
    logger.info(f"Connected to {device.device_name}")

    # 2. Mute L/R for Low ends
    logger.info("Muting Low Band (Left and Right)...")
    await device.async_set_mute("Low", "Left", True)
    await device.async_set_mute("Low", "Right", True)

    # 3. Wait 5s and Unmute
    await asyncio.sleep(5)
    logger.info("Unmuting Low Band...")
    await device.async_set_mute("Low", "Left", False)
    await device.async_set_mute("Low", "Right", False)

    # 4. Wait 5s and mute everything
    await asyncio.sleep(5)
    logger.info("Muting ALL bands...")
    await device.async_mute_all()

    # 5. Recall preset
    preset = 3
    logger.info(f"Recalling Preset {preset}...")
    await device.async_recall_preset(preset)

    await asyncio.sleep(10)
    logger.info("Unmuting ALL bands...")
    await device.async_unmute_all()

    await conn.disconnect()
    logger.info("Test complete.")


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

    await run_cycle(target_host, args.password)


if __name__ == "__main__":
    asyncio.run(main())
