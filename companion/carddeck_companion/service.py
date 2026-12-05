"""Main background service for the OS-agnostic, transport-independent CardDeck Companion.

Architecture (v0.6.0):
- Primary flow: Tablet <-> HTTP <-> Companion <-> Native OS Backend (zero Cardputer dependency).
- Optional peripheral: Cardputer <-> USB CDC / BLE GATT <-> Companion (independent).
- Decoupled workers:
  * Dedicated Telemetry thread (tiered CPU/RAM/Net/GPU/Procs/Disk — never blocks commands).
  * Dedicated Media thread (WinRT SMTC / MPRIS polling — never blocks audio or HTTP).
  * Direct fast-path Command Executor (execute_action) shared by HTTP and Cardputer.
"""

from __future__ import annotations

import logging
import signal
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .backends import create_backend
from .backends.base import EMPTY_MEDIA, PlatformBackend
from .ble_link import CardDeckBleLink
from .mouse_bridge import MouseBridgeConfig, MouseBridgeServer
from .pocket_remote import PocketRemoteConfig, PocketRemoteServer
from .protocol import (
    build_disp_ack,
    build_hid_key,
    build_macro_ack,
    build_macros_message,
    build_state_message,
    build_sys_message,
)
from .remote_display import (
    DEFAULT_HTTP_PORT,
    DEFAULT_VOL_STEP,
    DisplayAuthManager,
    RemoteDisplayServer,
    SharedDisplayState,
)
from .serial_link import CardDeckSerialLink

logger = logging.getLogger("carddeck.service")

POLL_MASTER_AUDIO_INTERVAL_S = 0.35
POLL_APPS_AUDIO_INTERVAL_S = 1.20
POLL_MEDIA_INTERVAL_S = 0.80
POLL_SYS_INTERVAL_S = 2.00
POLL_MACROS_WATCH_S = 2.50
KEEPALIVE_PUSH_INTERVAL_S = 2.00
LOOP_SLEEP_S = 0.030

ALLOWED_HTTP_ACTIONS = frozenset(
    {
        "media_play_pause",
        "media_next",
        "media_prev",
        "media_seek",
        "master_vol",
        "master_vol_set",
        "master_mute",
        "app_vol",
        "app_vol_set",
        "app_mute",
        "app_pin",
        "macro_run",
        "display_cmd",
    }
)


class CompanionService:
    """Transport-independent coordinator bridging OS services, Remote Display (HTTP), and optional Cardputer."""

    def __init__(
        self,
        explicit_port: str = "",
        config_dir: Optional[Path] = None,
        backend: Optional[PlatformBackend] = None,
        http_port: int = DEFAULT_HTTP_PORT,
        enable_remote_display: bool = True,
        enable_bluetooth: bool = True,
        enable_cardputer: bool = True,
        vol_step: int = DEFAULT_VOL_STEP,
        enable_mouse_bridge: bool = False,
        disable_pocket_remote: bool = False,
    ) -> None:
        if config_dir is None:
            config_dir = Path(__file__).resolve().parents[2] / "config"
        self._config_dir = config_dir
        self._backend = backend if backend is not None else create_backend(config_dir)

        self._enable_cardputer = bool(enable_cardputer)
        self._enable_bluetooth = bool(enable_bluetooth and enable_cardputer)
        self._usb = CardDeckSerialLink(explicit_port=explicit_port)
        self._ble = CardDeckBleLink()
        self._active_transport_name = ""

        self._running = False
        self._stop_event = threading.Event()
        self._media_wake = threading.Event()
        self._state_push_event = threading.Event()
        self._state_lock = threading.Lock()
        self._send_lock = threading.Lock()

        self._shared = SharedDisplayState(
            os_name=self._backend.capabilities.os_name,
            http_port=http_port,
            config_dir=config_dir,
            bluetooth_enabled=self._enable_bluetooth,
            vol_step=vol_step,
        )
        self._auth = DisplayAuthManager(config_dir)
        self._mouse_bridge = MouseBridgeServer(
            auth_manager=self._auth,
            config=MouseBridgeConfig.load(config_dir, force_enable=enable_mouse_bridge),
        )
        self._pocket_remote = PocketRemoteServer(
            auth_manager=self._auth,
            config=PocketRemoteConfig.load(config_dir, force_disable=disable_pocket_remote),
            is_mouse_bridge_captured=lambda: self._mouse_bridge.is_captured,
        )
        self._http_server: Optional[RemoteDisplayServer] = (
            RemoteDisplayServer(
                self._shared,
                http_port=http_port,
                action_handler=self.execute_http_action,
                artwork_provider=self._backend.media.get_artwork,
                auth_manager=self._auth,
                mouse_bridge_stats_provider=self._mouse_bridge.get_stats,
                pocket_remote_stats_provider=self._pocket_remote.get_stats,
            )
            if enable_remote_display
            else None
        )

        self._last_payload: Optional[bytes] = None
        self._last_master_poll = 0.0
        self._last_apps_poll = 0.0
        self._last_macros_watch = 0.0
        self._last_push = 0.0
        self._last_usb_try = 0.0
        self._usb_miss_streak = 0

        self._master_vol = -1
        self._master_mute = False
        self._apps: List[Dict[str, Any]] = []
        self._now_playing: Dict[str, Any] = dict(EMPTY_MEDIA)

        self._telemetry_thread: Optional[threading.Thread] = None
        self._media_thread: Optional[threading.Thread] = None

    @property
    def shared_state(self) -> SharedDisplayState:
        return self._shared

    @property
    def auth_token(self) -> str:
        return self._auth.token

    def _active_link(self) -> Optional[Any]:
        if not self._enable_cardputer:
            return None
        if self._usb.is_open:
            return self._usb
        if self._enable_bluetooth and self._ble.is_open:
            return self._ble
        return None

    def _safe_send(self, link: Optional[Any], payload: bytes) -> bool:
        if link is None:
            return False
        with self._send_lock:
            return bool(link.send_raw(payload))

    def _poll_master_audio(self) -> Tuple[int, bool]:
        vol, mute = self._backend.audio.get_master_state()
        with self._state_lock:
            self._master_vol = vol
            self._master_mute = mute
        self._shared.update_master_audio(vol, mute)
        return (vol, mute)

    def _poll_apps_audio(self) -> List[Dict[str, Any]]:
        apps = self._backend.audio.list_apps()
        with self._state_lock:
            self._apps = apps
        self._shared.update_apps(apps)
        return apps

    def _poll_media_once(self) -> Dict[str, Any]:
        now_playing = self._backend.media.poll()
        with self._state_lock:
            self._now_playing = now_playing
        self._shared.update_media(now_playing)
        return now_playing

    def _sync_macros(self, push_to_device: bool = True) -> None:
        rich_pages = self._backend.macros.get_rich_pages()
        self._shared.update_macros(rich_pages)
        if push_to_device:
            link = self._active_link()
            if link is not None:
                proto_pages = self._backend.macros.get_protocol_pages()
                self._safe_send(link, build_macros_message(proto_pages))

    def _push_state(self, force: bool = False) -> None:
        link = self._active_link()
        if link is None:
            return
        with self._state_lock:
            payload = build_state_message(
                self._master_vol,
                self._master_mute,
                self._now_playing,
                self._apps,
            )
        now = time.monotonic()
        if force or payload != self._last_payload or (now - self._last_push) >= KEEPALIVE_PUSH_INTERVAL_S:
            if self._safe_send(link, payload):
                self._last_payload = payload
                self._last_push = now

    def _push_full_sync(self) -> None:
        self._poll_master_audio()
        self._poll_apps_audio()
        self._media_wake.set()
        self._push_state(force=True)
        self._backend.macros.reload_if_changed()
        self._sync_macros(push_to_device=True)
        # Push cached telemetry immediately without blocking on a fresh poll
        link = self._active_link()
        if link is not None:
            sys_snap = self._shared.get_telemetry_payload().get("sys", {})
            if sys_snap.get("valid"):
                self._safe_send(link, build_sys_message(sys_snap))

    # ------------------------------------------------------------------
    # Transport-independent Action Executor (HTTP Tablet + Cardputer)
    # ------------------------------------------------------------------

    def _is_macro_confirmation_required(self, macro_id: str) -> bool:
        for page in self._backend.macros.get_rich_pages():
            for item in page.get("items", []):
                if item.get("id") == macro_id:
                    return bool(item.get("confirm", False))
        return False

    def execute_http_action(self, action: str, params: Dict[str, Any]) -> Tuple[bool, str, int]:
        """Execute an authorized Remote Display control command directly on the OS backend.

        Never forwards to Cardputer, never blocks on telemetry or Bluetooth.
        Returns (ok, message, http_status_code).
        """
        if action not in ALLOWED_HTTP_ACTIONS:
            return (False, "UNSUPPORTED ACTION", 400)

        try:
            if action == "master_vol":
                delta = params.get("delta")
                if not isinstance(delta, (int, float)) or isinstance(delta, bool):
                    return (False, "INVALID DELTA", 400)
                d = int(delta)
                if d == 0 or d < -25 or d > 25:
                    return (False, "DELTA OUT OF RANGE", 400)
                self._backend.audio.adjust_master_volume(d)
                vol, mute = self._poll_master_audio()
                self._state_push_event.set()
                return (True, f"VOL {vol}%" if not mute else "MUTED", 200)

            if action == "master_vol_set":
                level = params.get("level")
                if not isinstance(level, (int, float)) or isinstance(level, bool):
                    return (False, "INVALID LEVEL", 400)
                lvl = int(round(level))
                if lvl < 0 or lvl > 100:
                    return (False, "LEVEL OUT OF RANGE", 400)
                self._backend.audio.set_master_volume(lvl)
                vol, mute = self._poll_master_audio()
                self._state_push_event.set()
                return (True, f"VOL {vol}%" if not mute else "MUTED", 200)

            if action == "master_mute":
                self._backend.audio.toggle_master_mute()
                vol, mute = self._poll_master_audio()
                self._state_push_event.set()
                return (True, "MUTED" if mute else f"VOL {vol}%", 200)

            if action == "app_vol":
                app_id = params.get("id")
                delta = params.get("delta")
                if not isinstance(app_id, str) or not app_id.strip() or len(app_id) > 64:
                    return (False, "INVALID APP ID", 400)
                if not isinstance(delta, (int, float)) or isinstance(delta, bool):
                    return (False, "INVALID DELTA", 400)
                d = int(delta)
                if d == 0 or d < -25 or d > 25:
                    return (False, "DELTA OUT OF RANGE", 400)
                self._backend.audio.adjust_app_volume(app_id.strip(), d)
                self._poll_apps_audio()
                self._state_push_event.set()
                return (True, "APP VOL OK", 200)

            if action == "app_vol_set":
                app_id = params.get("id")
                level = params.get("level")
                if not isinstance(app_id, str) or not app_id.strip() or len(app_id) > 64:
                    return (False, "INVALID APP ID", 400)
                if not isinstance(level, (int, float)) or isinstance(level, bool):
                    return (False, "INVALID LEVEL", 400)
                lvl = int(round(level))
                if lvl < 0 or lvl > 100:
                    return (False, "LEVEL OUT OF RANGE", 400)
                self._backend.audio.set_app_volume(app_id.strip(), lvl)
                self._poll_apps_audio()
                self._state_push_event.set()
                return (True, "APP VOL OK", 200)

            if action == "app_mute":
                app_id = params.get("id")
                if not isinstance(app_id, str) or not app_id.strip() or len(app_id) > 64:
                    return (False, "INVALID APP ID", 400)
                self._backend.audio.toggle_app_mute(app_id.strip())
                self._poll_apps_audio()
                self._state_push_event.set()
                return (True, "APP MUTE OK", 200)

            if action == "app_pin":
                app_id = params.get("id")
                if not isinstance(app_id, str) or not app_id.strip() or len(app_id) > 64:
                    return (False, "INVALID APP ID", 400)
                pinned = self._backend.audio.toggle_app_pin(app_id.strip())
                self._poll_apps_audio()
                self._state_push_event.set()
                return (True, "PINNED" if pinned else "UNPINNED", 200)

            if action == "media_play_pause":
                ok = self._backend.media.play_pause()
                self._media_wake.set()
                return (ok, "PLAY/PAUSE" if ok else "MEDIA ERR", 200 if ok else 500)

            if action == "media_next":
                ok = self._backend.media.next_track()
                self._media_wake.set()
                return (ok, "NEXT TRACK" if ok else "MEDIA ERR", 200 if ok else 500)

            if action == "media_prev":
                ok = self._backend.media.prev_track()
                self._media_wake.set()
                return (ok, "PREV TRACK" if ok else "MEDIA ERR", 200 if ok else 500)

            if action == "media_seek":
                pos = params.get("pos")
                if not isinstance(pos, (int, float)) or isinstance(pos, bool) or pos < 0 or pos > 86400:
                    return (False, "INVALID POSITION", 400)
                ok = self._backend.media.seek_to(float(pos))
                if ok:
                    self._media_wake.set()
                    return (True, "SEEK OK", 200)
                return (False, "SEEK UNSUPPORTED", 400)

            if action == "macro_run":
                macro_id = params.get("id")
                if not isinstance(macro_id, str) or not macro_id.strip() or len(macro_id) > 48:
                    return (False, "INVALID MACRO ID", 400)
                mid = macro_id.strip()
                if self._is_macro_confirmation_required(mid) and not bool(params.get("confirmed", False)):
                    return (False, "CONFIRMATION REQUIRED", 400)
                result = self._backend.macros.execute(mid, allow_hid=False)
                self._shared.record_macro_ack(mid, result.ok, result.message)
                logger.info("HTTP Macro '%s' -> ok=%s (%s)", mid, result.ok, result.message)
                return (result.ok, result.message, 200 if result.ok else 400)

            if action == "display_cmd":
                cmd = params.get("cmd")
                if not isinstance(cmd, str) or not cmd.strip():
                    return (False, "INVALID DISPLAY CMD", 400)
                c = cmd.strip().lower()
                allowed_cmds = {
                    "toggle_theme",
                    "set_theme",
                    "cycle_accent",
                    "set_accent",
                    "toggle_blackout",
                    "set_blackout",
                    "toggle_view",
                    "overview",
                    "follow",
                    "set_screen",
                    "toggle_details",
                    "refresh",
                }
                if c not in allowed_cmds:
                    return (False, "UNSUPPORTED DISPLAY CMD", 400)
                screen = str(params.get("screen", "")) if isinstance(params.get("screen"), str) else ""
                value = str(params.get("value", "")) if params.get("value") is not None else ""
                disp = self._shared.apply_display_command(c, screen=screen, value=value)
                if c == "refresh":
                    self._poll_master_audio()
                    self._poll_apps_audio()
                    self._media_wake.set()
                    if self._backend.macros.reload_if_changed():
                        self._sync_macros(push_to_device=True)
                if "theme" in c:
                    msg = f"THEME:{disp['theme'].upper()}"
                elif "accent" in c:
                    msg = f"ACCENT:{disp['accent'].upper()}"
                else:
                    msg = "DISPLAY OK"
                return (True, msg, 200)
        except Exception as exc:
            logger.warning("HTTP action %s failed: %s", action, exc)
            return (False, "INTERNAL ERROR", 500)

        return (False, "UNHANDLED", 400)

    # ------------------------------------------------------------------
    # Optional Cardputer Command Handler (USB CDC / BLE GATT)
    # ------------------------------------------------------------------

    def _handle_cardputer_command(self, link: Any, msg: Dict[str, Any]) -> None:
        msg_type = msg.get("t")
        logger.debug("RX <- %s", msg)

        if msg_type == "hello":
            fw = str(msg.get("fw", ""))
            board = str(msg.get("board", ""))
            mode = str(msg.get("mode", ""))
            if mode:
                self._shared.set_device_mode(mode)
            if fw != link.device_fw or board != link.device_board:
                link.device_fw = fw
                link.device_board = board
                logger.info(
                    "CardDeck handshake (%s): board=%s fw=%s",
                    self._active_transport_name or "link",
                    board or "?",
                    fw or "?",
                )
            self._shared.set_device_connection(True, self._active_transport_name, board, fw)
            self._push_full_sync()
            return

        if msg_type == "pong":
            return

        if msg_type == "mode":
            mode = msg.get("mode")
            if isinstance(mode, str):
                self._shared.set_device_mode(mode)
            return

        if msg_type == "disp_cmd":
            cmd = msg.get("cmd")
            screen = str(msg.get("screen", "")) if isinstance(msg.get("screen"), str) else ""
            if isinstance(cmd, str) and cmd.strip():
                disp = self._shared.apply_display_command(cmd.strip(), screen)
                logger.info(
                    "Remote Display cmd '%s' -> mode=%s blackout=%s theme=%s",
                    cmd,
                    disp["view_mode"],
                    disp["blackout"],
                    disp["theme"],
                )
                self._safe_send(
                    link,
                    build_disp_ack(
                        disp["view_mode"],
                        disp["blackout"],
                        disp["show_details"],
                        disp.get("theme", "dark"),
                    ),
                )
                if cmd.strip().lower() == "refresh":
                    self._push_full_sync()
            return

        if msg_type == "refresh":
            self._push_full_sync()
            return

        if msg_type == "master_vol":
            delta = msg.get("delta")
            if isinstance(delta, (int, float)) and -100 <= delta <= 100:
                self._backend.audio.adjust_master_volume(int(delta))
                self._poll_master_audio()
                self._push_state(force=True)
            return

        if msg_type == "master_mute":
            self._backend.audio.toggle_master_mute()
            self._poll_master_audio()
            self._push_state(force=True)
            return

        if msg_type == "app_vol":
            app_id = msg.get("id")
            delta = msg.get("delta")
            if isinstance(app_id, str) and isinstance(delta, (int, float)) and -100 <= delta <= 100:
                self._backend.audio.adjust_app_volume(app_id, int(delta))
                self._poll_apps_audio()
                self._push_state(force=True)
            return

        if msg_type == "app_mute":
            app_id = msg.get("id")
            if isinstance(app_id, str):
                self._backend.audio.toggle_app_mute(app_id)
                self._poll_apps_audio()
                self._push_state(force=True)
            return

        if msg_type == "app_pin":
            app_id = msg.get("id")
            if isinstance(app_id, str):
                pinned = self._backend.audio.toggle_app_pin(app_id)
                logger.info("App %s %s", app_id, "pinned" if pinned else "unpinned")
                self._poll_apps_audio()
                self._push_state(force=True)
            return

        if msg_type == "macro_run":
            macro_id = msg.get("id")
            if isinstance(macro_id, str) and macro_id.strip():
                result = self._backend.macros.execute(macro_id.strip(), allow_hid=True)
                self._shared.record_macro_ack(macro_id.strip(), result.ok, result.message)
                logger.info("Macro '%s' -> ok=%s (%s)", macro_id, result.ok, result.message)
                if result.ok and result.hid_chord is not None:
                    self._safe_send(link, build_hid_key(result.hid_chord[0], result.hid_chord[1]))
                    time.sleep(0.015)
                self._safe_send(link, build_macro_ack(macro_id, result.ok, result.message))
            return

        logger.debug("Ignoring unsupported command type: %s", msg_type)

    # ------------------------------------------------------------------
    # Dedicated Background Collectors (Decoupled from Commands & HTTP)
    # ------------------------------------------------------------------

    def _telemetry_worker(self) -> None:
        while not self._stop_event.is_set():
            try:
                metrics = self._backend.telemetry.poll()
                if metrics is not None:
                    self._shared.update_telemetry(metrics)
                    link = self._active_link()
                    if link is not None:
                        self._safe_send(link, build_sys_message(metrics))
            except Exception as exc:
                logger.debug("Telemetry worker skipped cycle: %s", exc)
            self._stop_event.wait(POLL_SYS_INTERVAL_S)

    def _media_worker(self) -> None:
        while not self._stop_event.is_set():
            try:
                self._poll_media_once()
                self._state_push_event.set()
            except Exception as exc:
                logger.debug("Media worker skipped cycle: %s", exc)
            # Wake immediately if a media control command ran, else sleep POLL_MEDIA_INTERVAL_S
            woken = self._media_wake.wait(POLL_MEDIA_INTERVAL_S)
            if woken:
                self._media_wake.clear()
                # Small settle delay so player reflects Play/Pause or Next Track
                if not self._stop_event.wait(0.18):
                    try:
                        self._poll_media_once()
                        self._state_push_event.set()
                    except Exception:
                        pass

    def run(self) -> None:
        self._running = True
        self._stop_event.clear()
        self._backend.initialize()

        if self._enable_bluetooth:
            self._ble.start()

        # Populate fast local state immediately before starting HTTP
        self._poll_master_audio()
        self._poll_apps_audio()
        self._sync_macros(push_to_device=False)

        # Start HTTP server FIRST so tablet connects in < 500ms without waiting on SMTC/GPU
        if self._http_server is not None:
            self._http_server.start()

        # Start optional Mouse Bridge only when explicitly enabled in config or CLI
        if self._mouse_bridge.enabled:
            self._mouse_bridge.start()

        # Start Pocket Remote TCP server (still requires per-device remote_input authorization)
        if self._pocket_remote.enabled:
            self._pocket_remote.start()

        # Start independent telemetry & media collectors asynchronously
        self._telemetry_thread = threading.Thread(
            target=self._telemetry_worker, name="carddeck-telemetry", daemon=True
        )
        self._media_thread = threading.Thread(
            target=self._media_worker, name="carddeck-media", daemon=True
        )
        self._telemetry_thread.start()
        self._media_thread.start()

        def _stop(_signum: int, _frame: Any) -> None:
            self._running = False
            self._stop_event.set()
            self._media_wake.set()

        signal.signal(signal.SIGINT, _stop)
        signal.signal(signal.SIGTERM, _stop)

        mode_desc = (
            "Remote Display only (--no-cardputer)"
            if not self._enable_cardputer
            else (
                "Remote Display + USB CDC (--no-ble)"
                if not self._enable_bluetooth
                else "Remote Display + optional USB CDC / BLE GATT"
            )
        )
        logger.info("CardDeck Companion started (%s)", mode_desc)

        try:
            while self._running:
                now = time.monotonic()

                if self._enable_cardputer:
                    usb_backoff = min(8.0, 2.0 + self._usb_miss_streak * 2.0)
                    if not self._usb.is_open and (now - self._last_usb_try) >= usb_backoff:
                        self._last_usb_try = now
                        if self._usb.connect():
                            self._usb_miss_streak = 0
                            if self._enable_bluetooth:
                                self._ble.set_active(False)
                            self._active_transport_name = "USB CDC"
                            self._shared.set_device_connection(
                                True, "USB CDC", self._usb.device_board, self._usb.device_fw
                            )
                            self._last_payload = None
                            self._last_macros_watch = now
                            self._push_full_sync()
                        else:
                            self._usb_miss_streak = min(self._usb_miss_streak + 1, 4)

                    if self._enable_bluetooth:
                        self._ble.set_active(not self._usb.is_open)

                    link = self._active_link()
                    if link is None:
                        if self._active_transport_name != "":
                            self._active_transport_name = ""
                            self._shared.set_device_connection(False, "OFFLINE")
                    else:
                        expected_name = "USB CDC" if link is self._usb else "BLE GATT"
                        if self._active_transport_name != expected_name:
                            self._active_transport_name = expected_name
                            self._shared.set_device_connection(
                                True, expected_name, link.device_board, link.device_fw
                            )
                            self._last_payload = None
                            self._last_macros_watch = now
                            self._push_full_sync()

                        for msg in link.poll_messages():
                            self._handle_cardputer_command(link, msg)

                # Fast master volume check (~0.1 ms)
                if (now - self._last_master_poll) >= POLL_MASTER_AUDIO_INTERVAL_S:
                    self._last_master_poll = now
                    self._poll_master_audio()

                # App mixer session list (~20 ms, only every 1.2s unless command ran)
                if (now - self._last_apps_poll) >= POLL_APPS_AUDIO_INTERVAL_S:
                    self._last_apps_poll = now
                    self._poll_apps_audio()

                if (now - self._last_macros_watch) >= POLL_MACROS_WATCH_S:
                    self._last_macros_watch = now
                    if self._backend.macros.reload_if_changed():
                        self._sync_macros(push_to_device=True)

                force_push = self._state_push_event.is_set()
                if force_push:
                    self._state_push_event.clear()
                self._push_state(force=force_push)

                time.sleep(LOOP_SLEEP_S)
        finally:
            self._stop_event.set()
            self._media_wake.set()
            self._pocket_remote.stop()
            self._mouse_bridge.stop()
            if self._http_server is not None:
                self._http_server.stop()
            if self._telemetry_thread is not None:
                self._telemetry_thread.join(timeout=2.5)
            if self._media_thread is not None:
                self._media_thread.join(timeout=2.5)
            self._ble.stop()
            self._usb.close()
            self._backend.close()
            logger.info("CardDeck Companion stopped.")
