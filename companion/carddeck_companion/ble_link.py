"""Cross-platform BLE GATT Companion transport (Windows WinRT + Linux BlueZ via bleak).

Uses the Nordic UART Service (NUS) exposed alongside BLE HID on CardDeck so
Now Playing, Mixer, Macros, and System Monitor all work 100% wirelessly over
Bluetooth LE — zero Wi-Fi credentials, zero IP addresses, zero DNS.
"""

from __future__ import annotations

import asyncio
import logging
import queue
import sys
import threading
from typing import Any, Dict, List, Optional

from .protocol import MAX_LINE_BYTES, build_hello, decode_message

logger = logging.getLogger("carddeck.ble")

COMPANION_SERVICE_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"
COMPANION_RX_UUID      = "6e400002-b5a3-f393-e0a9-e50e24dcca9e"
COMPANION_TX_UUID      = "6e400003-b5a3-f393-e0a9-e50e24dcca9e"

try:
    from bleak import BleakClient, BleakScanner
    from bleak.backends.device import BLEDevice

    _BLEAK_AVAILABLE = True
except Exception:
    _BLEAK_AVAILABLE = False


async def _find_carddeck_ble_target(device_name: str = "CardDeck") -> Optional[str]:
    """Locate paired/advertising CardDeck BLE address (Windows WinRT fast path + Linux scan)."""
    name_low = device_name.lower()

    if sys.platform == "win32":
        try:
            from winrt.windows.devices.bluetooth import BluetoothConnectionStatus, BluetoothLEDevice
            from winrt.windows.devices.enumeration import DeviceInformation

            selector = BluetoothLEDevice.get_device_selector_from_pairing_state(True)
            infos = await DeviceInformation.find_all_async_aqs_filter(selector)
            for info in infos:
                if name_low in (info.name or "").lower():
                    ble_dev = await BluetoothLEDevice.from_id_async(info.id)
                    if ble_dev is not None and ble_dev.connection_status == BluetoothConnectionStatus.CONNECTED:
                        hex_addr = f"{ble_dev.bluetooth_address:012X}"
                        return ":".join(hex_addr[i : i + 2] for i in range(0, 12, 2))
        except Exception as exc:
            logger.debug("WinRT paired BLE lookup skipped: %s", exc)
        return None

    # Linux (BlueZ) / generic fallback via bleak scanner
    try:
        dev = await BleakScanner.find_device_by_filter(
            lambda d, ad: name_low in (d.name or "").lower()
            or COMPANION_SERVICE_UUID in [u.lower() for u in (ad.service_uuids or [])],
            timeout=3.0,
        )
        if dev is not None:
            return dev.address
    except Exception as exc:
        logger.debug("BLE scan skipped: %s", exc)
    return None


class CardDeckBleLink:
    """Thread-safe BLE GATT NDJSON client matching CardDeckSerialLink's interface."""

    def __init__(self, device_name: str = "CardDeck") -> None:
        self._device_name = device_name
        self._available = _BLEAK_AVAILABLE
        self._rx_messages: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._rx_buf = bytearray()
        self._tx_queue: Optional["asyncio.Queue[bytes]"] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None

        self._stop_event = threading.Event()
        self._enabled_event = threading.Event()
        self._connected_event = threading.Event()
        self._missing_service_warned = False

        self.address: str = ""
        self.device_fw: str = ""
        self.device_board: str = ""

    @property
    def is_available(self) -> bool:
        return self._available

    @property
    def is_open(self) -> bool:
        return self._connected_event.is_set()

    def start(self) -> None:
        if not self._available or self._thread is not None:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_thread, name="carddeck-ble", daemon=True)
        self._thread.start()

    def set_active(self, active: bool) -> None:
        """Enable BLE GATT link (when USB is absent) or pause it (when USB is active)."""
        if active:
            self._enabled_event.set()
        else:
            self._enabled_event.clear()

    def stop(self) -> None:
        self._enabled_event.clear()
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=3.0)
            self._thread = None

    def send_raw(self, payload: bytes) -> bool:
        if not self.is_open or self._loop is None or self._tx_queue is None:
            return False
        try:
            self._loop.call_soon_threadsafe(self._enqueue_tx, payload)
            return True
        except Exception:
            return False

    def _enqueue_tx(self, payload: bytes) -> None:
        if self._tx_queue is None:
            return
        # Keep queue bounded so stale telemetry never piles up
        if self._tx_queue.qsize() >= 12:
            try:
                self._tx_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        self._tx_queue.put_nowait(payload)

    def poll_messages(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        while True:
            try:
                out.append(self._rx_messages.get_nowait())
            except queue.Empty:
                break
        return out

    def _on_notify(self, _sender: Any, data: bytearray) -> None:
        self._rx_buf.extend(data)
        while True:
            nl = self._rx_buf.find(b"\n")
            if nl < 0:
                if len(self._rx_buf) > MAX_LINE_BYTES:
                    self._rx_buf.clear()
                break
            line = bytes(self._rx_buf[:nl]).rstrip(b"\r")
            del self._rx_buf[: nl + 1]
            msg = decode_message(line)
            if msg is not None:
                self._rx_messages.put(msg)

    def _run_thread(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            loop.run_until_complete(self._worker())
        finally:
            self._connected_event.clear()
            self._tx_queue = None
            self._loop = None
            loop.close()

    async def _worker(self) -> None:
        miss_streak = 0
        while not self._stop_event.is_set():
            if not self._enabled_event.is_set():
                miss_streak = 0
                await asyncio.sleep(0.5)
                continue

            target = await _find_carddeck_ble_target(self._device_name)
            if not target:
                # Progressive backoff when Cardputer is absent (2s -> 4s -> 8s -> 15s max)
                # so idle Bluetooth scanning uses virtually zero CPU.
                miss_streak = min(miss_streak + 1, 5)
                wait_s = min(15.0, 2.0 * (2 ** (miss_streak - 1)))
                slept = 0.0
                while slept < wait_s and not self._stop_event.is_set() and self._enabled_event.is_set():
                    await asyncio.sleep(0.5)
                    slept += 0.5
                continue

            miss_streak = 0

            disconnected = asyncio.Event()

            def _on_disc(_client: Any) -> None:
                disconnected.set()

            try:
                # Wrap MAC in BLEDevice on Windows so BleakClient skips advertisement scanning
                # and attaches directly to the already-connected paired BLE HID peripheral.
                target_arg: Any = (
                    BLEDevice(target, self._device_name, None)
                    if sys.platform == "win32"
                    else target
                )
                client_kwargs: Dict[str, Any] = {
                    "disconnected_callback": _on_disc,
                    "timeout": 8.0,
                }
                if sys.platform == "win32":
                    client_kwargs["winrt"] = {"use_cached_services": True}
                async with BleakClient(target_arg, **client_kwargs) as client:
                    # Verify Companion GATT service is present
                    has_rx = False
                    has_tx = False
                    for svc in client.services:
                        if svc.uuid.lower() == COMPANION_SERVICE_UUID:
                            for ch in svc.characteristics:
                                u = ch.uuid.lower()
                                if u == COMPANION_RX_UUID:
                                    has_rx = True
                                elif u == COMPANION_TX_UUID:
                                    has_tx = True
                    if not (has_rx and has_tx):
                        if not self._missing_service_warned:
                            logger.warning(
                                "BLE device %s (%s) is missing Companion GATT service. "
                                "If just updated, remove & re-pair 'CardDeck' once in Bluetooth settings.",
                                self._device_name,
                                target,
                            )
                            self._missing_service_warned = True
                        await asyncio.sleep(4.0)
                        continue

                    self._missing_service_warned = False
                    self._rx_buf.clear()
                    self._tx_queue = asyncio.Queue()
                    self.address = target

                    await client.start_notify(COMPANION_TX_UUID, self._on_notify)
                    self._connected_event.set()

                    mtu = getattr(client, "mtu_size", 23) or 23
                    chunk_size = max(20, min(180, int(mtu) - 3))
                    logger.info(
                        "Connected to CardDeck BLE GATT on %s (MTU=%d, chunk=%d)",
                        target,
                        mtu,
                        chunk_size,
                    )

                    await self._write_chunked(client, build_hello(), chunk_size)

                    while not self._stop_event.is_set() and self._enabled_event.is_set() and not disconnected.is_set():
                        try:
                            payload = await asyncio.wait_for(self._tx_queue.get(), timeout=0.2)
                        except asyncio.TimeoutError:
                            continue
                        await self._write_chunked(client, payload, chunk_size)

                    try:
                        await client.stop_notify(COMPANION_TX_UUID)
                    except Exception:
                        pass
            except Exception as exc:
                logger.debug("BLE GATT session ended (%s): %s", target, exc)
            finally:
                was_connected = self._connected_event.is_set()
                self._connected_event.clear()
                self._tx_queue = None
                self.address = ""
                if was_connected:
                    logger.info("Disconnected from CardDeck BLE GATT (%s)", target)

            await asyncio.sleep(1.2)

    @staticmethod
    async def _write_chunked(client: Any, payload: bytes, chunk_size: int) -> None:
        for i in range(0, len(payload), chunk_size):
            chunk = payload[i : i + chunk_size]
            await client.write_gatt_char(COMPANION_RX_UUID, chunk, response=False)
            if i + chunk_size < len(payload):
                await asyncio.sleep(0.008)
