#!/usr/bin/env python3
import argparse
import asyncio
import logging

from pydbxdriverack.connection import PA2Connection
from pydbxdriverack.device import PA2Device
from pydbxdriverack.discovery import async_discover_devices

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("monitor_script")


async def monitor(host: str, password: str):
    # 1. Connect
    conn = PA2Connection(host, password=password)
    await conn.connect()

    device = PA2Device(conn)
    await device.async_update_info()

    logger.info(f"Monitoring device: {device.device_name}")
    logger.info("Press Ctrl+C to stop.")

    try:
        while True:
            # 2. Fetch all levels
            data = await device.async_poll_meters()

            # 3. Print Output
            print("\n--- Live Status ---")
            for ch in ["Left", "Right"]:
                clip_status = "!! CLIPPING !!" if data["input"][ch]["clip"] else "OK"
                level = data["input"][ch]["level"]
                print(f"Input {ch}: {level} | {clip_status}")

            print("Limiter status:")
            for band, status in data["limiter"].items():
                trigger = "TRIPPED" if status["triggered"] else "Idle"
                print(f"  {band} Band: {trigger}")

            await asyncio.sleep(0.5)  # Refresh rate

    except KeyboardInterrupt:
        logger.info("Stopping monitor...")
    finally:
        await conn.disconnect()


async def main():
    parser = argparse.ArgumentParser(description="Monitor PA2 levels.")
    parser.add_argument("--host", help="Fixed IP address of the DriveRack PA2")
    parser.add_argument("--password", default="administrator", help="Device password")
    args = parser.parse_args()

    target_host = args.host
    if not target_host:
        ips = await async_discover_devices(timeout=3)
        if not ips:
            logger.error("No device found.")
            return
        target_host = ips[0]

    await monitor(target_host, args.password)


if __name__ == "__main__":
    asyncio.run(main())
