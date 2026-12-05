"""Embedded read-only LAN HTTP server + UDP discovery for CardDeck Remote Display.

Consumes the exact same state already collected by CompanionService (zero duplicate
polling), enforces LAN-only access, and serves a legacy-Android (ES5) dashboard.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import socket
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from . import PROTOCOL_VERSION, __version__
from .backends.base import EMPTY_MEDIA

logger = logging.getLogger("carddeck.remote")

DEFAULT_HTTP_PORT = 47321
DEFAULT_DISCOVERY_PORT = 47322
DISCOVERY_MAGIC = b"CARDDECK_DISCOVER_V1"

_WEB_DIR = Path(__file__).resolve().parent / "web"
_VALID_MODES = ("MEDIA", "MIXER", "MACROS", "SYSTEM", "HERMES")


def is_local_network_ip(ip_str: str) -> bool:
    """Allow only loopback, RFC1918 private LAN, or link-local clients."""
    try:
        addr = ipaddress.ip_address(ip_str)
        if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
            addr = addr.ipv4_mapped
        return bool(addr.is_private or addr.is_loopback or addr.is_link_local)
    except ValueError:
        return False


def get_local_lan_ips() -> List[str]:
    """Return non-loopback IPv4 LAN addresses of this host (best-effort, no internet needed)."""
    found: List[str] = []
    # Primary route probe (does not transmit any packet)
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127.") and not primary.startswith("169.254."):
                found.append(primary)
    except Exception:
        pass

    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in found:
                found.append(ip)
    except Exception:
        pass
    return found


class SharedDisplayState:
    """Thread-safe single source of truth shared between CompanionService and HTTP server."""

    def __init__(self, os_name: str, http_port: int = DEFAULT_HTTP_PORT) -> None:
        self._lock = threading.Lock()
        self._start_ts = time.time()
        self._os_name = os_name
        self._hostname = socket.gethostname()
        self._http_port = http_port

        self._rev = 1
        self._macros_rev = 1
        self._sys_rev = 0

        self._device: Dict[str, Any] = {
            "connected": False,
            "transport": "OFFLINE",
            "board": "",
            "fw": "",
            "mode": "MEDIA",
        }
        self._display: Dict[str, Any] = {
            "view_mode": "OVERVIEW",   # "OVERVIEW" | "FOLLOW"
            "pinned_screen": "",       # "" (auto) or explicit mode name
            "blackout": False,         # Software black rest screen
            "show_details": True,      # Toggle secondary details
            "refresh_seq": 0,
        }
        self._audio: Dict[str, Any] = {
            "master_vol": -1,
            "master_mute": False,
            "apps": [],
        }
        self._media: Dict[str, str] = dict(EMPTY_MEDIA)
        self._macros_pages: List[Dict[str, Any]] = []
        self._last_ack: Dict[str, Any] = {"id": "", "ok": True, "msg": "", "ts": 0}
        self._sys: Dict[str, Any] = {"valid": False}

    def set_device_connection(
        self,
        connected: bool,
        transport: str = "OFFLINE",
        board: str = "",
        fw: str = "",
    ) -> None:
        with self._lock:
            changed = (
                self._device["connected"] != connected
                or self._device["transport"] != transport
                or (board and self._device["board"] != board)
                or (fw and self._device["fw"] != fw)
            )
            self._device["connected"] = connected
            self._device["transport"] = transport if connected else "OFFLINE"
            if board:
                self._device["board"] = board
            if fw:
                self._device["fw"] = fw
            if changed:
                self._rev += 1

    def set_device_mode(self, mode: str) -> None:
        norm = mode.strip().upper()
        if norm not in _VALID_MODES:
            return
        with self._lock:
            if self._device["mode"] != norm:
                self._device["mode"] = norm
                self._rev += 1

    def update_audio_media(
        self,
        master_vol: int,
        master_mute: bool,
        apps: List[Dict[str, Any]],
        now_playing: Dict[str, str],
    ) -> None:
        next_audio = {
            "master_vol": int(master_vol),
            "master_mute": bool(master_mute),
            "apps": [
                {
                    "id": a["id"],
                    "name": a["name"],
                    "vol": int(a["vol"]),
                    "mute": bool(a["mute"]),
                    "pin": bool(a["pin"]),
                }
                for a in apps[:10]
            ],
        }
        next_media = {
            "st": now_playing.get("st", "NONE"),
            "title": now_playing.get("title", ""),
            "artist": now_playing.get("artist", ""),
            "app": now_playing.get("app", ""),
        }
        with self._lock:
            if next_audio != self._audio or next_media != self._media:
                self._audio = next_audio
                self._media = next_media
                self._rev += 1

    def update_macros(self, pages: List[Dict[str, Any]]) -> None:
        copied = [
            {
                "name": p.get("name", "PAGE"),
                "items": [{"id": it.get("id", ""), "lbl": it.get("lbl", "")} for it in p.get("items", [])],
            }
            for p in pages[:4]
        ]
        with self._lock:
            if copied != self._macros_pages:
                self._macros_pages = copied
                self._macros_rev += 1
                self._rev += 1

    def record_macro_ack(self, macro_id: str, ok: bool, msg: str) -> None:
        with self._lock:
            self._last_ack = {
                "id": macro_id,
                "ok": bool(ok),
                "msg": msg,
                "ts": int(time.time() * 1000),
            }
            self._rev += 1

    def update_telemetry(self, metrics: Optional[Dict[str, Any]]) -> None:
        with self._lock:
            if metrics is None:
                if self._sys.get("valid"):
                    self._sys = {"valid": False}
                    self._sys_rev += 1
            else:
                snap = dict(metrics)
                snap["valid"] = True
                self._sys = snap
                self._sys_rev += 1

    def apply_display_command(self, cmd: str, screen: str = "") -> Dict[str, Any]:
        """Handle Remote Display commands initiated exclusively by the Cardputer."""
        norm = cmd.strip().lower()
        with self._lock:
            if norm == "toggle_mode":
                self._display["view_mode"] = (
                    "FOLLOW" if self._display["view_mode"] == "OVERVIEW" else "OVERVIEW"
                )
                self._display["pinned_screen"] = ""
                self._display["blackout"] = False
            elif norm == "overview":
                self._display["view_mode"] = "OVERVIEW"
                self._display["pinned_screen"] = ""
                self._display["blackout"] = False
            elif norm == "follow":
                self._display["view_mode"] = "FOLLOW"
                self._display["pinned_screen"] = ""
                self._display["blackout"] = False
            elif norm == "select_screen":
                target = screen.strip().upper()
                if target in _VALID_MODES:
                    self._display["view_mode"] = "FOLLOW"
                    self._display["pinned_screen"] = target
                    self._display["blackout"] = False
            elif norm == "toggle_blackout":
                self._display["blackout"] = not self._display["blackout"]
            elif norm == "wake":
                self._display["blackout"] = False
            elif norm == "toggle_info":
                self._display["show_details"] = not self._display["show_details"]
            elif norm == "refresh":
                self._display["refresh_seq"] = int(self._display["refresh_seq"]) + 1
                self._macros_rev += 1

            self._rev += 1
            return dict(self._display)

    def get_state_payload(self) -> Dict[str, Any]:
        with self._lock:
            active_screen = (
                self._display["pinned_screen"]
                if self._display["pinned_screen"]
                else self._device["mode"]
            )
            return {
                "v": PROTOCOL_VERSION,
                "rev": self._rev,
                "macros_rev": self._macros_rev,
                "server_ts": int(time.time() * 1000),
                "server_up": int(time.time() - self._start_ts),
                "display": {
                    "view_mode": self._display["view_mode"],
                    "active_screen": active_screen,
                    "blackout": self._display["blackout"],
                    "show_details": self._display["show_details"],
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
                "hermes": {
                    "status": "STANDBY",
                    "available": False,
                },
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
        except Exception as exc:
            logger.warning("UDP discovery responder unavailable on port %d: %s", self._discovery_port, exc)
            return

        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="carddeck-udp-disc", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except Exception:
                pass
            self._sock = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def _loop(self) -> None:
        hostname = socket.gethostname()
        while not self._stop.is_set() and self._sock is not None:
            try:
                data, addr = self._sock.recvfrom(256)
            except socket.timeout:
                continue
            except OSError:
                break

            client_ip = addr[0]
            if not is_local_network_ip(client_ip):
                continue
            if data.strip() != DISCOVERY_MAGIC:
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
                pass


class RemoteDisplayServer:
    """Embedded LAN-only read-only HTTP server for the CardDeck Remote Display."""

    def __init__(
        self,
        state: SharedDisplayState,
        bind_host: str = "0.0.0.0",
        http_port: int = DEFAULT_HTTP_PORT,
        discovery_port: int = DEFAULT_DISCOVERY_PORT,
    ) -> None:
        self._state = state
        self._bind_host = bind_host
        self._http_port = http_port
        self._server: Optional[ThreadingHTTPServer] = None
        self._thread: Optional[threading.Thread] = None
        self._discovery = _DiscoveryResponder(http_port=http_port, discovery_port=discovery_port)

    @property
    def port(self) -> int:
        if self._server is not None:
            return int(self._server.server_address[1])
        return self._http_port

    def _make_handler(self) -> type[BaseHTTPRequestHandler]:
        state = self._state
        http_port = self._http_port
        hostname = socket.gethostname()

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format: str, *args: Any) -> None:
                logger.debug("HTTP %s - " + format, self.client_address[0], *args)

            def _check_lan_access(self) -> bool:
                client_ip = self.client_address[0]
                if not is_local_network_ip(client_ip):
                    self._send_bytes(
                        HTTPStatus.FORBIDDEN,
                        "text/plain; charset=utf-8",
                        b"403 Forbidden: local network only\n",
                    )
                    return False
                return True

            def _send_bytes(
                self,
                status: int,
                content_type: str,
                body: bytes,
                cors: bool = False,
            ) -> None:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
                self.send_header("Pragma", "no-cache")
                self.send_header("X-Content-Type-Options", "nosniff")
                if cors:
                    self.send_header("Access-Control-Allow-Origin", "*")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(body)

            def _send_json(self, obj: Dict[str, Any]) -> None:
                body = json.dumps(obj, separators=(",", ":"), ensure_ascii=True).encode("ascii")
                self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", body, cors=True)

            def _send_asset(self, filename: str, content_type: str) -> None:
                path = _WEB_DIR / filename
                if not path.exists():
                    self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not Found\n")
                    return
                self._send_bytes(HTTPStatus.OK, content_type, path.read_bytes())

            def do_HEAD(self) -> None:
                self.do_GET()

            def do_GET(self) -> None:
                if not self._check_lan_access():
                    return

                path = urlparse(self.path).path
                if path in ("/", "/index.html"):
                    self._send_asset("index.html", "text/html; charset=utf-8")
                elif path == "/style.css":
                    self._send_asset("style.css", "text/css; charset=utf-8")
                elif path == "/app.js":
                    self._send_asset("app.js", "application/javascript; charset=utf-8")
                elif path == "/api/state":
                    self._send_json(state.get_state_payload())
                elif path == "/api/telemetry":
                    self._send_json(state.get_telemetry_payload())
                elif path == "/api/static":
                    self._send_json(state.get_static_payload())
                elif path == "/api/health":
                    self._send_json(
                        {
                            "ok": True,
                            "v": PROTOCOL_VERSION,
                            "service": "carddeck-display",
                            "host": hostname,
                            "port": http_port,
                        }
                    )
                else:
                    self._send_bytes(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"404 Not Found\n")

            def _reject_write(self) -> None:
                if not self._check_lan_access():
                    return
                self._send_bytes(
                    HTTPStatus.METHOD_NOT_ALLOWED,
                    "text/plain; charset=utf-8",
                    b"405 Method Not Allowed (read-only display)\n",
                )

            do_POST = _reject_write
            do_PUT = _reject_write
            do_DELETE = _reject_write
            do_PATCH = _reject_write

        return Handler

    def start(self) -> bool:
        class _QuietThreadingHTTPServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address) -> None:
                import sys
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
        logger.info("Remote Display HTTP server ready (LAN-only, read-only): %s", ", ".join(urls))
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
