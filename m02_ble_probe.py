#!/usr/bin/env python3
# /// script
# requires-python = ">=3.12"
# dependencies = ["bleak>=2.0", "pillow"]
# ///
"""BLE transport prototype for the Phomemo M02 (Mr.in_M02) via bleak/CoreBluetooth.

No pairing, no /dev/cu.* port. Every step has a timeout and the connection is
always torn down in `finally`, so Ctrl-C or a crash leaves nothing wedged.

    uv run m02_ble_probe.py --scan            # list nearby devices, show M02 services
    uv run m02_ble_probe.py --test            # print a small test pattern
    uv run m02_ble_probe.py --raw payload.bin # send a pre-encoded ESC/POS payload

Drop-in idea for phomemo_cli.py: replace send_to_printer(payload) with
asyncio.run(send_ble(payload)).
"""
import argparse
import asyncio
import sys
import time

from bleak import BleakClient, BleakScanner

NAME_PREFIXES = ("Mr.in_M02", "M02")
WRITE_CHAR = "0000ff02-0000-1000-8000-00805f9b34fb"
NOTIFY_CHAR = "0000ff03-0000-1000-8000-00805f9b34fb"  # status: paper/cover/heat

CHUNK = 128        # bytes per write; known-good baseline for M02-family
PACE_S = 0.020     # delay between writes; raise if output garbles or truncates
SCAN_TIMEOUT = 10
CONNECT_TIMEOUT = 15
SETTLE_S = 2.0     # printer drops the job if we disconnect too soon


def _match(dev, adv) -> bool:
    name = adv.local_name or dev.name or ""
    return name.startswith(NAME_PREFIXES)


async def find_printer():
    dev = await BleakScanner.find_device_by_filter(_match, timeout=SCAN_TIMEOUT)
    if dev is None:
        sys.exit(
            "M02 not found over BLE. Is it on? If it is connected over Classic "
            "Bluetooth (serial port open, or another app), it may not advertise."
        )
    return dev


async def send_ble(payload: bytes, chunk: int = CHUNK, pace: float = PACE_S) -> None:
    dev = await find_printer()
    print(f"Found {dev.name} ({dev.address})")
    async with BleakClient(dev, timeout=CONNECT_TIMEOUT) as client:
        # mtu_size - 3 is the most one ATT write can carry; never exceed it.
        chunk = min(chunk, client.mtu_size - 3)
        print(f"Connected, MTU {client.mtu_size}, chunk {chunk}B, pace {pace * 1000:.0f}ms")

        def on_status(_char, data: bytearray):
            print(f"  status: {data.hex(' ')}")

        try:
            await asyncio.wait_for(client.start_notify(NOTIFY_CHAR, on_status), 5)
        except Exception as e:  # notifications are nice-to-have
            print(f"  (no status notifications: {e})")

        t0 = time.monotonic()
        for i in range(0, len(payload), chunk):
            await client.write_gatt_char(WRITE_CHAR, payload[i : i + chunk], response=False)
            await asyncio.sleep(pace)
        print(f"Sent {len(payload)}B in {time.monotonic() - t0:.1f}s")
        await asyncio.sleep(SETTLE_S)
    print("Disconnected")


async def scan() -> None:
    found = await BleakScanner.discover(timeout=SCAN_TIMEOUT, return_adv=True)
    for dev, adv in found.values():
        mark = "*" if _match(dev, adv) else " "
        print(f"{mark} {adv.rssi:4d} {dev.address} {adv.local_name or dev.name}")
    m02 = next((d for d, a in found.values() if _match(d, a)), None)
    if m02:
        async with BleakClient(m02, timeout=CONNECT_TIMEOUT) as client:
            for svc in client.services:
                print(f"service {svc.uuid}")
                for ch in svc.characteristics:
                    print(f"  {ch.uuid} {','.join(ch.properties)}")


def test_payload() -> bytes:
    """Checkerboard 384x96 using the same GS v 0 framing as phomemo_cli.py."""
    width_bytes, rows = 48, 96
    raster = bytearray()
    for y in range(rows):
        raster += (b"\xff\x00" if (y // 16) % 2 else b"\x00\xff") * (width_bytes // 2)
    hdr = b"\x1b\x40" + b"\x1d\x76\x30\x00" + bytes([width_bytes, 0, rows, 0])
    return hdr + raster + b"\x1b\x64\x06"


def main() -> None:
    p = argparse.ArgumentParser()
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--scan", action="store_true")
    g.add_argument("--test", action="store_true")
    g.add_argument("--raw", metavar="FILE")
    p.add_argument("--chunk", type=int, default=CHUNK)
    p.add_argument("--pace-ms", type=float, default=PACE_S * 1000)
    a = p.parse_args()
    try:
        if a.scan:
            asyncio.run(scan())
        else:
            data = test_payload() if a.test else open(a.raw, "rb").read()
            asyncio.run(send_ble(data, a.chunk, a.pace_ms / 1000))
    except KeyboardInterrupt:
        print("Interrupted; connection released.")


if __name__ == "__main__":
    main()
