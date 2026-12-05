"""Embedded LAN-only HTTP server and UDP discovery responder for CardDeck Remote Display.

Consumes the exact same shared state pipeline as the Cardputer (zero duplicate OS polling).
Supports authenticated, rate-limited, CSRF-protected POST /api/cmd control actions executed
directly against the local OS backend — completely independent of Cardputer/Bluetooth.
"""

from __future__ import annotations

from datetime import datetime
import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
import socket
import sys
import threading
import time
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from . import __version__
from .backends.base import EMPTY_MEDIA
from .devices import DeviceRecord, DeviceRegistry, LEGACY_STUDIO_DEVICE_ID
from .protocol import PROTOCOL_VERSION

logger = logging.getLogger("carddeck.remote")

DEFAULT_HTTP_PORT = 47321
DEFAULT_DISCOVERY_PORT = 47322
DISCOVERY_MAGIC = b"CARDDECK_DISCOVER_V1"
DEFAULT_VOL_STEP = 5

WEB_DIR = Path(__file__).resolve().parent / "web"
VALID_SCREENS = ("MEDIA", "MIXER", "MACROS", "SYSTEM")
VALID_THEMES = ("dark", "light", "retro")
VALID_ACCENTS = ("amber", "mint", "red", "blue")

MAX_POST_BODY_BYTES = 4096
RATE_LIMIT_BURST = 25.0
RATE_LIMIT_REFILL_PER_SEC = 12.0


def is_local_network_ip(ip_str: str) -> bool:
    """Return True only for loopback, private RFC1918/RFC4193, or link-local LAN addresses."""
    if not ip_str:
        return False
    clean = ip_str.split("%", 1)[0].strip()
    try:
        addr = ipaddress.ip_address(clean)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(addr.is_loopback or addr.is_private or addr.is_link_local)


def is_loopback_ip(ip_str: str) -> bool:
    if not ip_str:
        return False
    clean = ip_str.split("%", 1)[0].strip()
    try:
        addr = ipaddress.ip_address(clean)
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    return bool(addr.is_loopback)


def get_local_lan_ips() -> List[str]:
    """Return non-loopback private IPv4 addresses of this machine (primary route first)."""
    ips: List[str] = []

    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.0.2.1", 80))
            primary = probe.getsockname()[0]
            if primary and is_local_network_ip(primary) and not primary.startswith("127."):
                ips.append(primary)
        finally:
            probe.close()
    except OSError:
        pass

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and ip not in ips and is_local_network_ip(ip) and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass

    return ips


class DisplayAuthManager:
    """Manages legacy Studio token + individual per-device registry + HttpOnly sessions + rate limiting.

    Backwards compatibility:
    - config/remote_token.local.json continues to authenticate the Genesis GT-1440 seamlessly
      (exposed as device_id='studio-legacy').
    - New devices (CardDeck Pocket smartphones, browsers, additional tablets) receive individual
      secret tokens hashed in config/devices.local.json with per-device permissions & revocation.
    """

    def __init__(self, config_dir: Optional[Path]) -> None:
        self._lock = threading.Lock()
        self._token_path = (config_dir / "remote_token.local.json") if config_dir else None
        self._token = self._load_or_create_token()
        # Deterministic HMAC-derived HttpOnly session value so provisioned legacy tablets stay
        # authenticated seamlessly across companion restarts & PC reboots without exposing
        # the raw token or requiring a manual reload.
        self._session_mac = hmac.new(
            self._token.encode("utf-8"),
            b"carddeck-web-session-v1",
            hashlib.sha256,
        ).hexdigest()
        self._legacy_device = DeviceRecord(
            device_id=LEGACY_STUDIO_DEVICE_ID,
            name="Genesis GT-1440 (Studio)",
            device_type="tablet",
            profile="studio",
            token_hash=hashlib.sha256(self._token.encode("utf-8")).hexdigest(),
            permissions={"control": True, "remote_input": False},
            prefs={"theme": "dark", "accent": "amber"},
            revoked=False,
            created_at=int(time.time()),
            last_seen=0,
            last_ip="",
            is_legacy=True,
        )
        self._registry = DeviceRegistry(config_dir=config_dir, session_secret=self._token)
        self._buckets: Dict[str, Tuple[float, float]] = {}  # client_ip -> (tokens, last_ts)

    @property
    def token(self) -> str:
        return self._token

    @property
    def registry(self) -> DeviceRegistry:
        return self._registry

    def _load_or_create_token(self) -> str:
        if self._token_path is not None:
            try:
                if self._token_path.exists():
                    data = json.loads(self._token_path.read_text(encoding="utf-8"))
                    tok = str(data.get("token", "")).strip()
                    if len(tok) >= 16:
                        return tok
            except Exception as exc:
                logger.warning("Could not read remote auth token (%s): %s", self._token_path, exc)

        tok = secrets.token_hex(16)
        if self._token_path is not None:
            try:
                self._token_path.parent.mkdir(parents=True, exist_ok=True)
                self._token_path.write_text(
                    json.dumps({"token": tok}, indent=2) + "\n",
                    encoding="utf-8",
                )
            except Exception as exc:
                logger.warning("Could not persist remote auth token (%s): %s", self._token_path, exc)
        return tok

    def _touch_legacy(self, client_ip: str) -> DeviceRecord:
        with self._lock:
            self._legacy_device.last_seen = int(time.time())
            if client_ip:
                self._legacy_device.last_ip = client_ip
            return self._legacy_device

    def authenticate_token(self, candidate: str, client_ip: str = "") -> Optional[DeviceRecord]:
        if not candidate:
            return None
        clean = candidate.strip()
        if hmac.compare_digest(clean, self._token):
            return self._touch_legacy(client_ip)
        return self._registry.authenticate_token(clean, client_ip=client_ip)

    def authenticate_session(self, sid: str, client_ip: str = "") -> Optional[DeviceRecord]:
        if not sid:
            return None
        clean = sid.strip()
        if hmac.compare_digest(clean, self._session_mac):
            return self._touch_legacy(client_ip)
        return self._registry.authenticate_session(clean, client_ip=client_ip)

    def verify_token(self, candidate: str) -> bool:
        return self.authenticate_token(candidate) is not None

    def create_session(self, client_ip: str) -> str:
        return self._session_mac

    def create_session_for_device(self, dev: Optional[DeviceRecord], client_ip: str = "") -> str:
        if dev is None or dev.is_legacy:
            return self._session_mac
        return self._registry.session_mac_for(dev)

    def verify_session(self, sid: str) -> bool:
        return self.authenticate_session(sid) is not None

    def list_devices_public(self, include_revoked: bool = False) -> List[Dict[str, Any]]:
        items = self._registry.list_devices(include_revoked=include_revoked)
        with self._lock:
            if self._legacy_device.last_seen > 0:
                items.insert(0, self._legacy_device.to_public_dict())
        return items

    def check_rate_limit(self, client_ip: str) -> bool:
        now = time.monotonic()
        with self._lock:
            tokens, last_ts = self._buckets.get(client_ip, (RATE_LIMIT_BURST, now))
            elapsed = max(0.0, now - last_ts)
            tokens = min(RATE_LIMIT_BURST, tokens + elapsed * RATE_LIMIT_REFILL_PER_SEC)
            if tokens < 1.0:
                self._buckets[client_ip] = (tokens, now)
                return False
            self._buckets[client_ip] = (tokens - 1.0, now)
            return True


class SharedDisplayState:
    """Thread-safe snapshot store shared between CompanionService, Cardputer, and Remote Display."""

    def __init__(
        self,
        os_name: str,
        http_port: int = DEFAULT_HTTP_PORT,
        config_dir: Optional[Path] = None,
        bluetooth_enabled: bool = True,
        vol_step: int = DEFAULT_VOL_STEP,
    ) -> None:
        self._lock = threading.RLock()
        self._os_name = os_name
        self._http_port = http_port
        self._hostname = socket.gethostname()
        self._start_ts = time.time()
        self._prefs_path = (config_dir / "display_prefs.json") if config_dir else None

        self._rev = 1
        self._macros_rev = 1
        self._sys_rev = 0

        self._device: Dict[str, Any] = {
            "connected": False,
            "transport": "OFFLINE",
            "board": "",
            "fw": "",
            "mode": "MEDIA",
            "bt_enabled": bool(bluetooth_enabled),
        }
        self._display: Dict[str, Any] = {
            "view_mode": "OVERVIEW",   # OVERVIEW | FOLLOW
            "active_screen": "MEDIA",
            "blackout": False,
            "show_details": True,
            "theme": "dark",           # dark | light | retro
            "accent": "amber",         # amber | mint | red | blue
            "vol_step": max(1, min(20, int(vol_step))),
            "refresh_seq": 0,
        }
        self._audio: Dict[str, Any] = {
            "master_vol": -1,
            "master_mute": False,
            "apps": [],
        }
        self._media: Dict[str, Any] = dict(EMPTY_MEDIA)
        self._macros_pages: List[Dict[str, Any]] = []
        self._last_ack: Dict[str, Any] = {"id": "", "ok": True, "msg": "", "ts": 0}
        self._sys: Dict[str, Any] = {
            "cpu": -1,
            "gpu": -1,
            "ram": -1,
            "ram_u": 0.0,
            "ram_t": 0.0,
            "ctemp": -1,
            "gtemp": -1,
            "rx": 0,
            "tx": 0,
            "disk_f": -1,
            "disk_p": -1,
            "up": 0,
            "top": [],
            "valid": False,
        }
        self._load_prefs()

    def _load_prefs(self) -> None:
        if self._prefs_path is None or not self._prefs_path.exists():
            return
        try:
            data = json.loads(self._prefs_path.read_text(encoding="utf-8"))
            theme = str(data.get("theme", "dark")).strip().lower()
            if theme in VALID_THEMES:
                self._display["theme"] = theme
            accent = str(data.get("accent", "amber")).strip().lower()
            if accent in VALID_ACCENTS:
                self._display["accent"] = accent
            step = data.get("vol_step")
            if isinstance(step, int) and 1 <= step <= 20:
                self._display["vol_step"] = step
        except Exception as exc:
            logger.warning("Could not read display prefs (%s): %s", self._prefs_path, exc)

    def _save_prefs(self) -> None:
        if self._prefs_path is None:
            return
        try:
            self._prefs_path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "theme": self._display["theme"],
                "accent": self._display["accent"],
                "vol_step": self._display["vol_step"],
            }
            self._prefs_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except Exception as exc:
            logger.warning("Could not save display prefs (%s): %s", self._prefs_path, exc)

    def set_device_connection(
        self, connected: bool, transport: str, board: str = "", fw: str = ""
    ) -> None:
        with self._lock:
            changed = (
                self._device["connected"] != connected
                or self._device["transport"] != transport
                or (board and self._device["board"] != board)
                or (fw and self._device["fw"] != fw)
            )
            self._device["connected"] = connected
            self._device["transport"] = transport
            if board:
                self._device["board"] = board
            if fw:
                self._device["fw"] = fw
            if not connected and self._display["view_mode"] == "FOLLOW":
                # Gracefully return to OVERVIEW if Cardputer disconnects while in FOLLOW
                self._display["view_mode"] = "OVERVIEW"
                changed = True
            if changed:
                self._rev += 1

    def set_device_mode(self, mode: str) -> None:
        clean = mode.strip().upper()
        if clean not in VALID_SCREENS:
            return
        with self._lock:
            if self._device["mode"] != clean:
                self._device["mode"] = clean
                if self._display["view_mode"] == "FOLLOW":
                    self._display["active_screen"] = clean
                self._rev += 1

    def apply_display_command(self, cmd: str, screen: str = "", value: str = "") -> Dict[str, Any]:
        c = cmd.strip().lower()
        with self._lock:
            if c in ("toggle_view", "toggle_mode"):
                if self._display["view_mode"] == "OVERVIEW" and self._device["connected"]:
                    self._display["view_mode"] = "FOLLOW"
                    self._display["active_screen"] = self._device["mode"]
                else:
                    self._display["view_mode"] = "OVERVIEW"
                self._display["blackout"] = False
            elif c == "overview":
                self._display["view_mode"] = "OVERVIEW"
                self._display["blackout"] = False
            elif c == "follow":
                if self._device["connected"]:
                    self._display["view_mode"] = "FOLLOW"
                    self._display["active_screen"] = self._device["mode"]
                self._display["blackout"] = False
            elif c == "set_screen":
                target = screen.strip().upper()
                if target in VALID_SCREENS:
                    self._display["view_mode"] = "FOLLOW"
                    self._display["active_screen"] = target
                    self._display["blackout"] = False
            elif c == "toggle_blackout":
                self._display["blackout"] = not self._display["blackout"]
            elif c == "set_blackout":
                want = str(value).strip().lower() in ("1", "true", "on", "yes")
                self._display["blackout"] = want
            elif c in ("toggle_details", "toggle_info"):
                self._display["show_details"] = not self._display["show_details"]
            elif c == "toggle_theme":
                self._display["theme"] = "light" if self._display["theme"] == "dark" else "dark"
                self._save_prefs()
            elif c == "set_theme":
                theme = value.strip().lower()
                if theme in VALID_THEMES and self._display["theme"] != theme:
                    self._display["theme"] = theme
                    self._save_prefs()
            elif c == "cycle_accent":
                idx = VALID_ACCENTS.index(self._display["accent"]) if self._display["accent"] in VALID_ACCENTS else 0
                self._display["accent"] = VALID_ACCENTS[(idx + 1) % len(VALID_ACCENTS)]
                self._save_prefs()
            elif c == "set_accent":
                acc = value.strip().lower()
                if acc in VALID_ACCENTS and self._display["accent"] != acc:
                    self._display["accent"] = acc
                    self._save_prefs()
            elif c == "refresh":
                self._display["refresh_seq"] += 1
            self._rev += 1
            return dict(self._display)

    def update_master_audio(self, master_vol: int, master_mute: bool) -> None:
        with self._lock:
            if self._audio["master_vol"] != master_vol or self._audio["master_mute"] != master_mute:
                self._audio["master_vol"] = master_vol
                self._audio["master_mute"] = master_mute
                self._rev += 1

    def update_apps(self, apps: List[Dict[str, Any]]) -> None:
        apps_copy = [dict(a) for a in apps]
        with self._lock:
            if self._audio["apps"] != apps_copy:
                self._audio["apps"] = apps_copy
                self._rev += 1

    def update_media(self, now_playing: Dict[str, Any]) -> None:
        media_copy = dict(EMPTY_MEDIA)
        media_copy.update(now_playing)
        with self._lock:
            if self._media != media_copy:
                self._media = media_copy
                self._rev += 1

    def update_audio_media(
        self,
        master_vol: int,
        master_mute: bool,
        apps: List[Dict[str, Any]],
        now_playing: Dict[str, Any],
    ) -> None:
        self.update_master_audio(master_vol, master_mute)
        self.update_apps(apps)
        self.update_media(now_playing)

    def update_macros(self, pages: List[Dict[str, Any]]) -> None:
        pages_copy = [
            {"name": p["name"], "items": [dict(it) for it in p.get("items", [])]}
            for p in pages
        ]
        with self._lock:
            if self._macros_pages != pages_copy:
                self._macros_pages = pages_copy
                self._macros_rev += 1
                self._rev += 1

    def record_macro_ack(self, macro_id: str, ok: bool, message: str) -> None:
        with self._lock:
            self._last_ack = {
                "id": macro_id,
                "ok": bool(ok),
                "msg": message,
                "ts": int(time.time() * 1000),
            }
            self._rev += 1

    def update_telemetry(self, metrics: Optional[Dict[str, Any]]) -> None:
        if metrics is None:
            return
        with self._lock:
            self._sys = {
                "cpu": metrics.get("cpu", -1),
                "gpu": metrics.get("gpu", -1),
                "ram": metrics.get("ram", -1),
                "ram_u": metrics.get("ram_u", 0.0),
                "ram_t": metrics.get("ram_t", 0.0),
                "ctemp": metrics.get("ctemp", -1),
                "gtemp": metrics.get("gtemp", -1),
                "rx": metrics.get("rx", 0),
                "tx": metrics.get("tx", 0),
                "disk_f": metrics.get("disk_f", -1),
                "disk_p": metrics.get("disk_p", -1),
                "up": metrics.get("up", 0),
                "top": list(metrics.get("top", [])),
                "valid": True,
            }
            self._sys_rev += 1

    def get_state_payload(
        self,
        mouse_bridge_info: Optional[Dict[str, Any]] = None,
        pocket_remote_info: Optional[Dict[str, Any]] = None,
        caller_device: Optional[DeviceRecord] = None,
    ) -> Dict[str, Any]:
        now_local = datetime.now().astimezone()
        utc_off = now_local.utcoffset()
        utc_offset_min = int(round(utc_off.total_seconds() / 60.0)) if utc_off is not None else 0
        now_ms = int(now_local.timestamp() * 1000)

        with self._lock:
            active_screen = (
                self._display["active_screen"]
                if self._display["view_mode"] == "FOLLOW"
                else self._device["mode"]
            )
            mb = mouse_bridge_info if mouse_bridge_info is not None else {"enabled": False, "connected": False, "captured": False}
            pr = pocket_remote_info if pocket_remote_info is not None else {"enabled": False, "connected": False}
            me_info: Dict[str, Any]
            if caller_device is not None:
                me_info = {
                    "authenticated": True,
                    "device_id": caller_device.device_id,
                    "name": caller_device.name,
                    "profile": caller_device.profile,
                    "permissions": dict(caller_device.permissions),
                    "prefs": dict(caller_device.prefs),
                }
            else:
                me_info = {"authenticated": False}
            return {
                "v": PROTOCOL_VERSION,
                "rev": self._rev,
                "macros_rev": self._macros_rev,
                "server_ts": now_ms,
                "server_up": int(time.time() - self._start_ts),
                "clock": {
                    "epoch_ms": now_ms,
                    "utc_offset_min": utc_offset_min,
                    "tz": now_local.tzname() or "",
                },
                "mouse_bridge": {
                    "enabled": bool(mb.get("enabled", False)),
                    "connected": bool(mb.get("connected", False)),
                    "captured": bool(mb.get("captured", False)),
                },
                "pocket_remote": {
                    "enabled": bool(pr.get("enabled", False)),
                    "backend_available": bool(pr.get("backend_available", False)),
                    "connected": bool(pr.get("connected", False)),
                    "device_id": pr.get("device_id", ""),
                    "device_name": pr.get("device_name", ""),
                    "port": int(pr.get("port", 0) or 0),
                },
                "me": me_info,
                "display": {
                    "view_mode": self._display["view_mode"],
                    "active_screen": active_screen,
                    "blackout": self._display["blackout"],
                    "show_details": self._display["show_details"],
                    "theme": self._display["theme"],
                    "accent": self._display["accent"],
                    "vol_step": self._display["vol_step"],
                    "refresh_seq": self._display["refresh_seq"],
                },
                "device": dict(self._device),
                "audio": {
                    "master_vol": self._audio["master_vol"],
                    "master_mute": self._audio["master_mute"],
                    "apps": list(self._audio["apps"]),
                },
                "media": dict(self._media),
                "last_ack": dict(self._last_ack),
            }

    def get_telemetry_payload(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "v": PROTOCOL_VERSION,
                "rev": self._sys_rev,
                "server_ts": int(time.time() * 1000),
                "sys": dict(self._sys),
            }

    def get_static_payload(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "v": PROTOCOL_VERSION,
                "macros_rev": self._macros_rev,
                "macros": {"pages": list(self._macros_pages)},
                "server": {
                    "version": __version__,
                    "os": self._os_name,
                    "host": self._hostname,
                    "ips": get_local_lan_ips(),
                    "port": self._http_port,
                    "vol_step": self._display["vol_step"],
                },
            }


class _DiscoveryResponder:
    """Lightweight LAN UDP broadcast responder for zero-config IP rediscovery on Android."""

    def __init__(self, http_port: int, discovery_port: int = DEFAULT_DISCOVERY_PORT) -> None:
        self._http_port = http_port
        self._discovery_port = discovery_port
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._sock: Optional[socket.socket] = None

    def start(self) -> None:
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("0.0.0.0", self._discovery_port))
            sock.settimeout(0.5)
            self._sock = sock
        except OSError as exc:
            logger.warning("UDP discovery responder unavailable on port %d: %s", self._discovery_port, exc)
            return

        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="carddeck-udp", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _run(self) -> None:
        hostname = socket.gethostname()
        while not self._stop.is_set() and self._sock is not None:
            try:
                data, addr = self._sock.recvfrom(512)
            except socket.timeout:
                continue
            except OSError:
                break

            client_ip = addr[0]
            if not is_local_network_ip(client_ip):
                continue
            if DISCOVERY_MAGIC not in data:
                continue

            reply = json.dumps(
                {
                    "v": PROTOCOL_VERSION,
                    "service": "carddeck-display",
                    "host": hostname,
                    "ips": get_local_lan_ips(),
                    "port": self._http_port,
                },
                separators=(",", ":"),
            ).encode("utf-8")
            try:
                self._sock.sendto(reply, addr)
            except OSError:
                continue


class RemoteDisplayServer:
    """Embedded LAN-only HTTP server serving the interactive Remote Display & control API."""

    def __init__(
        self,
        state: SharedDisplayState,
        http_port: int = DEFAULT_HTTP_PORT,
        discovery_port: int = DEFAULT_DISCOVERY_PORT,
        bind_host: str = "0.0.0.0",
        action_handler: Optional[Callable[[str, Dict[str, Any]], Tuple[bool, str, int]]] = None,
        artwork_provider: Optional[Callable[[], Tuple[Optional[bytes], str, int]]] = None,
        auth_manager: Optional[DisplayAuthManager] = None,
        mouse_bridge_stats_provider: Optional[Callable[[], Dict[str, Any]]] = None,
        pocket_remote_stats_provider: Optional[Callable[[], Dict[str, Any]]] = None,
    ) -> None:
        self._state = state
        self._http_port = http_port
        self._bind_host = bind_host
        self._action_handler = action_handler
        self._artwork_provider = artwork_provider
        self._auth = auth_manager if auth_manager is not None else DisplayAuthManager(None)
        self._mouse_stats_provider = mouse_bridge_stats_provider
        self._pocket_stats_provider = pocket_remote_stats_provider
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._discovery = _DiscoveryResponder(http_port=http_port, discovery_port=discovery_port)

    @property
    def port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self._http_port

    @property
    def auth_token(self) -> str:
        return self._auth.token

    def _make_handler(self) -> type:
        state = self._state
        http_port = self._http_port
        hostname = socket.gethostname()
        action_handler = self._action_handler
        artwork_provider = self._artwork_provider
        auth = self._auth
        mouse_stats_provider = self._mouse_stats_provider
        pocket_stats_provider = self._pocket_stats_provider

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, fmt: str, *args: Any) -> None:
                logger.debug("HTTP %s - " + fmt, self.address_string(), *args)

            def _client_ip(self) -> str:
                return str(self.client_address[0]) if self.client_address else ""

            def _check_lan_access(self) -> bool:
                if is_local_network_ip(self._client_ip()):
                    return True
                self._send_bytes(
                    HTTPStatus.FORBIDDEN,
                    "text/plain; charset=utf-8",
                    b"403 Forbidden (LAN only)\n",
                )
                return False

            def _send_bytes(
                self,
                status: HTTPStatus,
                content_type: str,
                body: bytes,
                extra_headers: Optional[List[Tuple[str, str]]] = None,
                cache_control: str = "no-store, no-cache, must-revalidate, max-age=0",
            ) -> None:
                self.send_response(int(status))
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", cache_control)
                self.send_header("Pragma", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.send_header("X-Frame-Options", "DENY")
                self.send_header("Connection", "close")
                if extra_headers:
                    for k, v in extra_headers:
                        self.send_header(k, v)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _send_json(
                self,
                payload: Dict[str, Any],
                status: HTTPStatus = HTTPStatus.OK,
                extra_headers: Optional[List[Tuple[str, str]]] = None,
            ) -> None:
                raw = json.dumps(payload, separators=(",", ":"), ensure_ascii=True).encode("utf-8")
                self._send_bytes(status, "application/json; charset=utf-8", raw, extra_headers=extra_headers)

            def _send_asset(
                self,
                filename: str,
                content_type: str,
                extra_headers: Optional[List[Tuple[str, str]]] = None,
            ) -> None:
                web_root = WEB_DIR.resolve()
                asset_path = (web_root / filename).resolve()
                try:
                    asset_path.relative_to(web_root)
                except ValueError:
                    self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"404 Not Found\n")
                    return
                if not asset_path.is_file():
                    self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"404 Not Found\n")
                    return
                self._send_bytes(
                    HTTPStatus.OK,
                    content_type,
                    asset_path.read_bytes(),
                    extra_headers=extra_headers,
                )

            def _extract_session_cookie(self) -> str:
                raw = self.headers.get("Cookie", "")
                if not raw:
                    return ""
                jar = SimpleCookie()
                try:
                    jar.load(raw)
                except Exception:
                    return ""
                morsel = jar.get("carddeck_sid")
                return morsel.value if morsel is not None else ""

            def _authenticate_request(self) -> Optional[DeviceRecord]:
                ip = self._client_ip()
                token_hdr = self.headers.get("X-CardDeck-Token", "")
                if token_hdr:
                    dev = auth.authenticate_token(token_hdr, client_ip=ip)
                    if dev is not None:
                        return dev
                sid = self._extract_session_cookie()
                if sid:
                    dev = auth.authenticate_session(sid, client_ip=ip)
                    if dev is not None:
                        return dev
                return None

            def _is_authenticated_request(self) -> bool:
                return self._authenticate_request() is not None

            def _issue_cookie_if_authorized(self) -> List[Tuple[str, str]]:
                extra: List[Tuple[str, str]] = []
                ip = self._client_ip()
                token_hdr = self.headers.get("X-CardDeck-Token", "")
                if token_hdr:
                    dev = auth.authenticate_token(token_hdr, client_ip=ip)
                    if dev is not None:
                        sid = auth.create_session_for_device(dev, ip)
                        extra.append(("Set-Cookie", f"carddeck_sid={sid}; Path=/; HttpOnly"))
                        return extra
                if is_loopback_ip(ip):
                    sid = auth.create_session(ip)
                    extra.append(("Set-Cookie", f"carddeck_sid={sid}; Path=/; HttpOnly"))
                return extra

            def _read_json_body(self) -> Optional[Dict[str, Any]]:
                try:
                    content_len = int(self.headers.get("Content-Length", "0"))
                except ValueError:
                    self._send_json({"ok": False, "msg": "BAD LENGTH"}, status=HTTPStatus.BAD_REQUEST)
                    return None
                if content_len <= 0 or content_len > MAX_POST_BODY_BYTES:
                    self._send_json({"ok": False, "msg": "INVALID BODY SIZE"}, status=HTTPStatus.BAD_REQUEST)
                    return None
                raw = self.rfile.read(content_len)
                try:
                    body = json.loads(raw.decode("utf-8"))
                except Exception:
                    self._send_json({"ok": False, "msg": "INVALID JSON"}, status=HTTPStatus.BAD_REQUEST)
                    return None
                if not isinstance(body, dict):
                    self._send_json({"ok": False, "msg": "INVALID PAYLOAD"}, status=HTTPStatus.BAD_REQUEST)
                    return None
                return body

            def _check_same_origin(self) -> bool:
                host_hdr = (self.headers.get("Host") or "").strip().lower()
                for hdr_name in ("Origin", "Referer"):
                    val = (self.headers.get(hdr_name) or "").strip()
                    if not val:
                        continue
                    try:
                        parsed = urlparse(val)
                        if parsed.scheme != "http":
                            return False
                        netloc = (parsed.netloc or "").lower()
                        if host_hdr and netloc != host_hdr:
                            return False
                    except Exception:
                        return False
                return True

            def do_HEAD(self) -> None:
                self.do_GET()

            def do_GET(self) -> None:
                if not self._check_lan_access():
                    return

                path = urlparse(self.path).path
                if path in ("/", "/index.html"):
                    extra = self._issue_cookie_if_authorized()
                    self._send_asset("index.html", "text/html; charset=utf-8", extra_headers=extra)
                elif path == "/style.css":
                    self._send_asset("style.css", "text/css; charset=utf-8")
                elif path == "/app.js":
                    self._send_asset("app.js", "application/javascript; charset=utf-8")
                elif path in ("/pocket", "/pocket/", "/pocket/index.html"):
                    extra = self._issue_cookie_if_authorized()
                    self._send_asset("pocket/index.html", "text/html; charset=utf-8", extra_headers=extra)
                elif path == "/pocket/style.css":
                    self._send_asset("pocket/style.css", "text/css; charset=utf-8")
                elif path == "/pocket/app.js":
                    self._send_asset("pocket/app.js", "application/javascript; charset=utf-8")
                elif path == "/api/state":
                    caller = self._authenticate_request()
                    mb_info = mouse_stats_provider() if mouse_stats_provider is not None else None
                    pr_info = pocket_stats_provider() if pocket_stats_provider is not None else None
                    self._send_json(
                        state.get_state_payload(
                            mouse_bridge_info=mb_info,
                            pocket_remote_info=pr_info,
                            caller_device=caller,
                        )
                    )
                elif path == "/api/telemetry":
                    self._send_json(state.get_telemetry_payload())
                elif path == "/api/static":
                    self._send_json(state.get_static_payload())
                elif path == "/api/devices":
                    if not (is_loopback_ip(self._client_ip()) or self._is_authenticated_request()):
                        self._send_json({"ok": False, "msg": "UNAUTHORIZED"}, status=HTTPStatus.UNAUTHORIZED)
                        return
                    self._send_json({"ok": True, "devices": auth.list_devices_public(include_revoked=is_loopback_ip(self._client_ip()))})
                elif path == "/api/artwork":
                    if artwork_provider is None:
                        self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"No artwork\n")
                        return
                    img, mime, _rev = artwork_provider()
                    if not img:
                        self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"No artwork\n")
                        return
                    self._send_bytes(
                        HTTPStatus.OK,
                        mime or "image/jpeg",
                        img,
                        cache_control="private, max-age=300",
                    )
                elif path == "/api/health":
                    health_payload: Dict[str, Any] = {
                        "ok": True,
                        "v": PROTOCOL_VERSION,
                        "service": "carddeck-display",
                        "host": hostname,
                        "port": http_port,
                        "pocket_url": "/pocket",
                    }
                    if mouse_stats_provider is not None:
                        mb = mouse_stats_provider()
                        if mb.get("enabled"):
                            health_payload["mouse_bridge_port"] = mb.get("port")
                    if pocket_stats_provider is not None:
                        pr = pocket_stats_provider()
                        if pr.get("enabled") and pr.get("backend_available"):
                            health_payload["pocket_remote_port"] = pr.get("port")
                    self._send_json(health_payload)
                elif path == "/api/mouse_bridge":
                    if mouse_stats_provider is not None:
                        self._send_json(mouse_stats_provider())
                    else:
                        self._send_json({"enabled": False})
                elif path == "/api/pocket_remote":
                    if pocket_stats_provider is not None:
                        self._send_json(pocket_stats_provider())
                    else:
                        self._send_json({"enabled": False})
                else:
                    self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"404 Not Found\n")

            def do_POST(self) -> None:
                if not self._check_lan_access():
                    return

                path = urlparse(self.path).path

                # Loopback-only local admin endpoints (pairing PIN generation, provisioning, permissions, revocation)
                if path.startswith("/api/admin/"):
                    if not is_loopback_ip(self._client_ip()):
                        self._send_json({"ok": False, "msg": "ADMIN LOOPBACK ONLY"}, status=HTTPStatus.FORBIDDEN)
                        return
                    body = self._read_json_body()
                    if body is None:
                        return
                    if path == "/api/admin/pair":
                        info = auth.registry.create_pairing_pin(
                            allow_remote=bool(body.get("allow_remote", False)),
                            profile=str(body.get("profile", "pocket")),
                            label_hint=str(body.get("name", "")),
                            ttl_s=float(body.get("ttl_s", 180)),
                        )
                        self._send_json({"ok": True, **info})
                        return
                    if path == "/api/admin/devices/provision":
                        dev, tok = auth.registry.provision_device(
                            name=str(body.get("name", "CardDeck Pocket")),
                            device_type=str(body.get("device_type", "smartphone")),
                            profile=str(body.get("profile", "pocket")),
                            allow_remote=bool(body.get("allow_remote", False)),
                            device_id=str(body.get("device_id", "")),
                        )
                        self._send_json({"ok": True, "device": dev.to_public_dict(), "token": tok})
                        return
                    if path == "/api/admin/devices/permissions":
                        did = str(body.get("device_id", "")).strip()
                        dev = auth.registry.set_permissions(
                            did,
                            control=body["control"] if isinstance(body.get("control"), bool) else None,
                            remote_input=body["remote_input"] if isinstance(body.get("remote_input"), bool) else None,
                        )
                        if dev is None:
                            self._send_json({"ok": False, "msg": "DEVICE NOT FOUND"}, status=HTTPStatus.NOT_FOUND)
                            return
                        self._send_json({"ok": True, "device": dev.to_public_dict()})
                        return
                    if path == "/api/admin/devices/revoke":
                        did = str(body.get("device_id", "")).strip()
                        if not auth.registry.revoke_device(did):
                            self._send_json({"ok": False, "msg": "DEVICE NOT FOUND"}, status=HTTPStatus.NOT_FOUND)
                            return
                        self._send_json({"ok": True, "revoked": did})
                        return
                    self._send_json({"ok": False, "msg": "NOT FOUND"}, status=HTTPStatus.NOT_FOUND)
                    return

                if path not in ("/api/cmd", "/api/pair/claim", "/api/devices/prefs") or (
                    path == "/api/cmd" and action_handler is None
                ):
                    self._send_bytes(
                        HTTPStatus.METHOD_NOT_ALLOWED,
                        "text/plain; charset=utf-8",
                        b"405 Method Not Allowed\n",
                    )
                    return

                # Anti-CSRF: require custom request header + same-origin check on all LAN POSTs
                if self.headers.get("X-CardDeck-Requested-With") != "CardDeckUI":
                    self._send_json(
                        {"ok": False, "msg": "MISSING CSRF HEADER"},
                        status=HTTPStatus.FORBIDDEN,
                    )
                    return

                if not self._check_same_origin():
                    self._send_json(
                        {"ok": False, "msg": "CROSS-ORIGIN BLOCKED"},
                        status=HTTPStatus.FORBIDDEN,
                    )
                    return

                # Device pairing claim (exchanges single-use 6-digit PIN for per-device token + HttpOnly cookie)
                if path == "/api/pair/claim":
                    body = self._read_json_body()
                    if body is None:
                        return
                    dev, tok, err = auth.registry.claim_pairing_pin(
                        pin=str(body.get("pin", "")),
                        name=str(body.get("name", "CardDeck Pocket")),
                        device_type=str(body.get("device_type", "smartphone")),
                        profile=str(body.get("profile", "pocket")),
                        client_ip=self._client_ip(),
                    )
                    if dev is None:
                        st = HTTPStatus.TOO_MANY_REQUESTS if "TOO MANY" in err else HTTPStatus.UNAUTHORIZED
                        self._send_json({"ok": False, "msg": err}, status=st)
                        return
                    sid = auth.create_session_for_device(dev, self._client_ip())
                    self._send_json(
                        {
                            "ok": True,
                            "device_id": dev.device_id,
                            "token": tok,
                            "device": dev.to_public_dict(),
                        },
                        extra_headers=[("Set-Cookie", f"carddeck_sid={sid}; Path=/; HttpOnly")],
                    )
                    return

                # Per-device UI preferences update (theme, accent, orientation, sensitivity, etc.)
                if path == "/api/devices/prefs":
                    caller = self._authenticate_request()
                    if caller is None:
                        self._send_json({"ok": False, "msg": "UNAUTHORIZED"}, status=HTTPStatus.UNAUTHORIZED)
                        return
                    body = self._read_json_body()
                    if body is None:
                        return
                    if caller.is_legacy:
                        self._send_json({"ok": True, "prefs": dict(caller.prefs)})
                        return
                    updated = auth.registry.update_prefs(caller.device_id, body)
                    if updated is None:
                        self._send_json({"ok": False, "msg": "UNAUTHORIZED"}, status=HTTPStatus.UNAUTHORIZED)
                        return
                    self._send_json({"ok": True, "prefs": updated})
                    return

                if path != "/api/cmd" or action_handler is None:
                    self._send_bytes(
                        HTTPStatus.METHOD_NOT_ALLOWED,
                        "text/plain; charset=utf-8",
                        b"405 Method Not Allowed\n",
                    )
                    return

                # Authentication: provisioned HttpOnly session cookie or X-CardDeck-Token header
                caller = self._authenticate_request()
                if caller is None:
                    self._send_json(
                        {"ok": False, "msg": "UNAUTHORIZED"},
                        status=HTTPStatus.UNAUTHORIZED,
                    )
                    return

                if not caller.has_permission("control"):
                    self._send_json(
                        {"ok": False, "msg": "CONTROL PERMISSION DENIED"},
                        status=HTTPStatus.FORBIDDEN,
                    )
                    return

                # Rate limiting per client IP
                if not auth.check_rate_limit(self._client_ip()):
                    self._send_json(
                        {"ok": False, "msg": "RATE LIMITED"},
                        status=HTTPStatus.TOO_MANY_REQUESTS,
                    )
                    return

                body = self._read_json_body()
                if body is None:
                    return

                action = body.get("action")
                if not isinstance(action, str) or not action.strip():
                    self._send_json({"ok": False, "msg": "MISSING ACTION"}, status=HTTPStatus.BAD_REQUEST)
                    return

                t0 = time.perf_counter()
                ok, msg, status_code = action_handler(action.strip(), body)
                latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                mb_info = mouse_stats_provider() if mouse_stats_provider is not None else None
                pr_info = pocket_stats_provider() if pocket_stats_provider is not None else None
                self._send_json(
                    {
                        "ok": ok,
                        "msg": msg,
                        "latency_ms": latency_ms,
                        "state": state.get_state_payload(
                            mouse_bridge_info=mb_info,
                            pocket_remote_info=pr_info,
                            caller_device=caller,
                        ),
                    },
                    status=HTTPStatus(status_code),
                )

            def _reject_write(self) -> None:
                if not self._check_lan_access():
                    return
                self._send_bytes(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    "text/plain; charset=utf-8",
                    b"405 Method Not Allowed\n",
                )

            do_PUT = _reject_write
            do_DELETE = _reject_write
            do_PATCH = _reject_write
            do_OPTIONS = _reject_write

        return Handler

    def start(self) -> bool:
        class _QuietThreadingHTTPServer(ThreadingHTTPServer):
            def handle_error(self, request: Any, client_address: Any) -> None:
                exc = sys.exc_info()[1]
                if isinstance(exc, (ConnectionResetError, ConnectionAbortedError, BrokenPipeError, TimeoutError)):
                    return
                super().handle_error(request, client_address)

        try:
            httpd = _QuietThreadingHTTPServer((self._bind_host, self._http_port), self._make_handler())
            httpd.daemon_threads = True
            self._server = httpd
        except Exception as exc:
            logger.error("Failed to start Remote Display HTTP server on port %d: %s", self._http_port, exc)
            return False

        self._thread = threading.Thread(
            target=httpd.serve_forever,
            kwargs={"poll_interval": 0.5},
            name="carddeck-http",
            daemon=True,
        )
        self._thread.start()
        self._discovery.start()

        ips = get_local_lan_ips()
        urls = [f"http://{ip}:{self.port}/" for ip in ips] or [f"http://127.0.0.1:{self.port}/"]
        logger.info("Remote Display HTTP server ready (LAN-only, authenticated control): %s", ", ".join(urls))
        return True

    def stop(self) -> None:
        self._discovery.stop()
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
