"""Main background loop for the OS-agnostic CardDeck Companion service (USB CDC + BLE GATT)."""

from __future__ import annotations

import logging
import signal
import time
from pathlib import Path
from typing import Any, Dict, Optional

from .backends import create_backend
from .backends.base import EMPTY_MEDIA, PlatformBackend
from .ble_link import CardDeckBleLink
from .protocol import (
    build_hid_key,
    build_macro_ack,
    build_macros_message,
    build_state_message,
    build_sys_message,
)
from .serial_link import CardDeckSerialLink

logger = logging.getLogger("carddeck.service")

POLL_AUDIO_INTERVAL_S = 0.30
POLL_MEDIA_INTERVAL_S = 0.75
POLL_SYS_INTERVAL_S = 2.00
POLL_MACROS_WATCH_S = 2.00
KEEPALIVE_PUSH_INTERVAL_S = 2.00
RECONNECT_INTERVAL_S = 1.50
LOOP_SLEEP_S = 0.025


class CompanionService:
    """Bridges an OS-specific PlatformBackend and CardDeck over USB CDC or BLE GATT."""

    def __init__(
        self,
        explicit_port: str = "",
        config_dir: Optional[Path] = None,
        backend: Optional[PlatformBackend] = None,
    ) -> None:
        if config_dir is None:
            config_dir = Path(__file__).resolve().parents[2] / "config"
        self._backend = backend if backend is not None else create_backend(config_dir)
        self._usb = CardDeckSerialLink(explicit_port=explicit_port)
        self._ble = CardDeckBleLink()
        self._active_transport_name = ""
        self._running = False

        self._last_payload: Optional[bytes] = None
        self._last_audio_poll = 0.0
        self._last_media_poll = 0.0
        self._last_sys_poll = 0.0
        self._last_macros_watch = 0.0
        self._last_push = 0.0
        self._last_reconnect_try = 0.0

        self._master_vol = -1
        self._master_mute = False
        self._apps: list[Dict[str, Any]] = []
        self._now_playing: Dict[str, str] = dict(EMPTY_MEDIA)

    def _active_link(self) -> Optional[Any]:
        if self._usb.is_open:
            return self._usb
        if self._ble.is_open:
            return self._ble
        return None

    def _poll_audio(self) -> None:
        self._master_vol, self._master_mute = self._backend.audio.get_master_state()
        self._apps = self._backend.audio.list_apps()

    def _poll_media(self) -> None:
        self._now_playing = self._backend.media.poll()

    def _push_state(self, force: bool = False) -> None:
        link = self._active_link()
        if link is None:
            return
        payload = build_state_message(
            self._master_vol,
            self._master_mute,
            self._now_playing,
            self._apps,
        )
        now = time.monotonic()
        if force or payload != self._last_payload or (now - self._last_push) >= KEEPALIVE_PUSH_INTERVAL_S:
            if link.send_raw(payload):
                self._last_payload = payload
                self._last_push = now

    def _push_macros(self) -> None:
        link = self._active_link()
        if link is None:
            return
        pages = self._backend.macros.get_protocol_pages()
        link.send_raw(build_macros_message(pages))

    def _push_telemetry(self) -> None:
        link = self._active_link()
        if link is None:
            return
        metrics = self._backend.telemetry.poll()
        if metrics is not None:
            link.send_raw(build_sys_message(metrics))

    def _push_full_sync(self) -> None:
        self._poll_audio()
        self._poll_media()
        self._push_state(force=True)
        time.sleep(0.03)
        self._backend.macros.reload_if_changed()
        self._push_macros()
        time.sleep(0.03)
        self._push_telemetry()

    def _handle_command(self, link: Any, msg: Dict[str, Any]) -> None:
        msg_type = msg.get("t")
        logger.debug("RX <- %s", msg)

        if msg_type == "hello":
            fw = str(msg.get("fw", ""))
            board = str(msg.get("board", ""))
            if fw != link.device_fw or board != link.device_board:
                link.device_fw = fw
                link.device_board = board
                logger.info(
                    "CardDeck handshake (%s): board=%s fw=%s",
                    self._active_transport_name or "link",
                    board or "?",
                    fw or "?",
                )
            self._push_full_sync()
            return

        if msg_type == "pong":
            return

        if msg_type == "refresh":
            self._push_full_sync()
            return

        if msg_type == "master_vol":
            delta = msg.get("delta")
            if isinstance(delta, (int, float)) and -100 <= delta <= 100:
                self._backend.audio.adjust_master_volume(int(delta))
                self._poll_audio()
                self._push_state(force=True)
            return

        if msg_type == "master_mute":
            self._backend.audio.toggle_master_mute()
            self._poll_audio()
            self._push_state(force=True)
            return

        if msg_type == "app_vol":
            app_id = msg.get("id")
            delta = msg.get("delta")
            if isinstance(app_id, str) and isinstance(delta, (int, float)) and -100 <= delta <= 100:
                self._backend.audio.adjust_app_volume(app_id, int(delta))
                self._poll_audio()
                self._push_state(force=True)
            return

        if msg_type == "app_mute":
            app_id = msg.get("id")
            if isinstance(app_id, str):
                self._backend.audio.toggle_app_mute(app_id)
                self._poll_audio()
                self._push_state(force=True)
            return

        if msg_type == "app_pin":
            app_id = msg.get("id")
            if isinstance(app_id, str):
                pinned = self._backend.audio.toggle_app_pin(app_id)
                logger.info("App %s %s", app_id, "pinned" if pinned else "unpinned")
                self._poll_audio()
                self._push_state(force=True)
            return

        if msg_type == "macro_run":
            macro_id = msg.get("id")
            if isinstance(macro_id, str) and macro_id.strip():
                result = self._backend.macros.execute(macro_id.strip())
                logger.info(
                    "Macro '%s' -> ok=%s (%s)%s",
                    macro_id,
                    result.ok,
                    result.message,
                    f" hid=({result.hid_chord[0]:#x},{result.hid_chord[1]:#x})" if result.hid_chord else "",
                )
                if result.ok and result.hid_chord is not None:
                    link.send_raw(build_hid_key(result.hid_chord[0], result.hid_chord[1]))
                    time.sleep(0.015)
                link.send_raw(build_macro_ack(macro_id, result.ok, result.message))
            return

        logger.debug("Ignoring unsupported command type: %s", msg_type)

    def run(self) -> None:
        self._running = True
        self._backend.initialize()
        self._ble.start()

        def _stop(_signum: int, _frame: Any) -> None:
            self._running = False

        signal.signal(signal.SIGINT, _stop)
        signal.signal(signal.SIGTERM, _stop)

        logger.info("CardDeck Companion started (auto USB CDC + BLE GATT)")

        try:
            while self._running:
                now = time.monotonic()

                # Try USB CDC first (preferred when plugged in)
                if not self._usb.is_open and (now - self._last_reconnect_try) >= RECONNECT_INTERVAL_S:
                    self._last_reconnect_try = now
                    if self._usb.connect():
                        self._ble.set_active(False)
                        self._active_transport_name = "USB CDC"
                        self._last_payload = None
                        self._last_sys_poll = now
                        self._last_macros_watch = now
                        self._push_full_sync()

                # When USB is unplugged, automatically activate BLE GATT companion link
                self._ble.set_active(not self._usb.is_open)

                link = self._active_link()
                if link is None:
                    self._active_transport_name = ""
                    time.sleep(0.15)
                    continue

                expected_name = "USB CDC" if link is self._usb else "BLE GATT"
                if self._active_transport_name != expected_name:
                    self._active_transport_name = expected_name
                    self._last_payload = None
                    self._last_sys_poll = now
                    self._last_macros_watch = now
                    self._push_full_sync()

                for msg in link.poll_messages():
                    self._handle_command(link, msg)

                if (now - self._last_audio_poll) >= POLL_AUDIO_INTERVAL_S:
                    self._last_audio_poll = now
                    self._poll_audio()

                if (now - self._last_media_poll) >= POLL_MEDIA_INTERVAL_S:
                    self._last_media_poll = now
                    self._poll_media()

                if (now - self._last_sys_poll) >= POLL_SYS_INTERVAL_S:
                    self._last_sys_poll = now
                    self._push_telemetry()

                if (now - self._last_macros_watch) >= POLL_MACROS_WATCH_S:
                    self._last_macros_watch = now
                    if self._backend.macros.reload_if_changed():
                        self._push_macros()

                self._push_state(force=False)
                time.sleep(LOOP_SLEEP_S)
        finally:
            self._ble.stop()
            self._usb.close()
            self._backend.close()
            logger.info("CardDeck Companion stopped.")
