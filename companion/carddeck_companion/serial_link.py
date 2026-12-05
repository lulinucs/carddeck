"""Auto-detecting, auto-reconnecting USB CDC serial transport for CardDeck."""

from __future__ import annotations

import logging
import time
from typing import Any, Dict, List, Optional

import serial
from serial.tools import list_ports

from .protocol import MAX_LINE_BYTES, build_hello, decode_message

logger = logging.getLogger("carddeck.serial")

ESPRESSIF_VID = 0x303A
ESPRESSIF_PID = 0x1001


def find_carddeck_ports(explicit_port: str = "") -> List[str]:
    """Return candidate serial ports for CardDeck's TinyUSB CDC interface."""
    if explicit_port:
        return [explicit_port]

    preferred: List[str] = []
    fallback: List[str] = []

    for info in list_ports.comports():
        hwid = (info.hwid or "").upper()
        location = (getattr(info, "location", "") or "").upper()
        if info.vid == ESPRESSIF_VID and info.pid == ESPRESSIF_PID:
            # TinyUSB Composite CDC uses interface 1 (Windows: MI_01, Linux: :1.1);
            # ESP32-S3 ROM bootloader USB-Serial/JTAG uses interface 0 (MI_00 / :1.0).
            if "MI_01" in hwid or ":1.1" in location or ":1.1" in hwid:
                preferred.append(info.device)
            elif "MI_00" not in hwid and ":1.0" not in location and ":1.0" not in hwid:
                fallback.append(info.device)

    return preferred + fallback


class CardDeckSerialLink:
    """Non-blocking NDJSON serial client with automatic reconnect."""

    def __init__(self, explicit_port: str = "", baudrate: int = 115200) -> None:
        self._explicit_port = explicit_port
        self._baudrate = baudrate
        self._ser: Optional[serial.Serial] = None
        self._rx_buf = bytearray()
        self.port_name: str = ""
        self.device_fw: str = ""
        self.device_board: str = ""

    @property
    def is_open(self) -> bool:
        return self._ser is not None and self._ser.is_open

    def connect(self) -> bool:
        if self.is_open:
            return True

        candidates = find_carddeck_ports(self._explicit_port)
        for port in candidates:
            try:
                ser = serial.Serial()
                ser.port = port
                ser.baudrate = self._baudrate
                ser.timeout = 0
                ser.write_timeout = 0.5
                # TinyUSB CDC requires DTR=True for tud_cdc_n_connected() TX readiness.
                # Explicitly toggle DTR False -> True (with RTS=False at 115200bps)
                # so Windows always emits SET_CONTROL_LINE_STATE even after hot-replug.
                ser.dsrdtr = False
                ser.rtscts = False
                ser.dtr = False
                ser.rts = False
                ser.open()
                time.sleep(0.03)
                ser.dtr = True
                time.sleep(0.03)

                self._ser = ser
                self.port_name = port
                self._rx_buf.clear()
                logger.info("Connected to CardDeck USB CDC on %s", port)
                self.send_raw(build_hello())
                return True
            except Exception as exc:
                logger.debug("Could not open %s: %s", port, exc)
        return False

    def close(self) -> None:
        if self._ser is not None:
            port = self.port_name
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
            self.port_name = ""
            self._rx_buf.clear()
            if port:
                logger.info("Disconnected from %s", port)

    def send_raw(self, payload: bytes) -> bool:
        if not self.is_open or self._ser is None:
            return False
        try:
            self._ser.write(payload)
            return True
        except Exception as exc:
            logger.warning("Serial write failed on %s: %s", self.port_name, exc)
            self.close()
            return False

    def poll_messages(self) -> List[Dict[str, Any]]:
        if not self.is_open or self._ser is None:
            return []

        messages: List[Dict[str, Any]] = []
        try:
            waiting = self._ser.in_waiting
            if waiting > 0:
                chunk = self._ser.read(min(waiting, 2048))
                if chunk:
                    self._rx_buf.extend(chunk)
        except Exception as exc:
            logger.warning("Serial read failed on %s: %s", self.port_name, exc)
            self.close()
            return messages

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
                messages.append(msg)

        return messages
