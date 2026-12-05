"""Low-latency authenticated LAN Pocket Remote server (Smartphone -> PC mouse & keyboard).

Conceptually the inverse of Mouse Bridge (PC -> Genesis):
- Isolated, LAN-only persistent TCP channel (TCP_NODELAY=1, default port 47324).
- Requires BOTH:
  1. Global enablement in config/pocket_remote.json (can be disabled companion-wide at any time).
  2. Individual device authentication via DeviceRegistry token AND explicit `remote_input: true`
     permission on that specific device.
- Strict input validation:
  * Monotonic sequence numbers per session (drops duplicates & replayed packets).
  * Per-session token-bucket rate limiter.
  * Whitelist-only special keys & clamped relative deltas.
  * NEVER logs or stores typed text content.
- Arbitration with Mouse Bridge:
  * Checks `is_mouse_bridge_captured()` before synthesizing mouse events; refuses mouse control
    while physical mouse is actively captured onto Genesis (returns `BUSY` and releases held state).
  * Single active Pocket Remote controller at a time (same device_id may seamlessly reconnect;
    a second device gets `ERR BUSY` rather than fighting over the cursor).
- Safety recovery:
  * Heartbeat watchdog (timeout 4.0s), explicit `R` release command on app background,
    revocation hook from DeviceRegistry, and guaranteed `release_all()` on disconnect/exit.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import secrets
import socket
import sys
import threading
import time
from typing import Any, Callable, Dict, Optional

from .backends.base import RemoteInputBackend
from .remote_display import DisplayAuthManager, is_local_network_ip

logger = logging.getLogger("carddeck.pocket_remote")

DEFAULT_POCKET_REMOTE_PORT = 47324
MAX_TEXT_BYTES = 128
MAX_LINE_BYTES = 512

_BUTTON_MAP = {
    "L": "left",
    "R": "right",
    "M": "middle",
}


@dataclass
class PocketRemoteConfig:
    enabled: bool = True
    port: int = DEFAULT_POCKET_REMOTE_PORT
    heartbeat_timeout_s: float = 4.0
    max_events_per_sec: float = 180.0
    burst_events: float = 70.0

    @classmethod
    def load(cls, config_dir: Optional[Path], force_disable: bool = False) -> "PocketRemoteConfig":
        cfg = cls()
        if config_dir is not None:
            path = config_dir / "pocket_remote.json"
            if path.exists():
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        cfg.enabled = bool(raw.get("enabled", cfg.enabled))
                        port = raw.get("port", cfg.port)
                        if isinstance(port, int) and 1024 <= port <= 65535:
                            cfg.port = port
                        hb = raw.get("heartbeat_timeout_s", cfg.heartbeat_timeout_s)
                        if isinstance(hb, (int, float)) and 2.0 <= float(hb) <= 15.0:
                            cfg.heartbeat_timeout_s = float(hb)
                        rate = raw.get("max_events_per_sec", cfg.max_events_per_sec)
                        if isinstance(rate, (int, float)) and 30.0 <= float(rate) <= 400.0:
                            cfg.max_events_per_sec = float(rate)
                except Exception as exc:
                    logger.warning("Failed to parse %s (using defaults): %s", path, exc)
        if force_disable:
            cfg.enabled = False
        return cfg


def create_remote_input_backend() -> RemoteInputBackend:
    if sys.platform == "win32":
        from .backends.windows.remote_input import WindowsRemoteInputBackend

        return WindowsRemoteInputBackend()
    if sys.platform.startswith("linux"):
        from .backends.linux.remote_input import LinuxRemoteInputBackend

        return LinuxRemoteInputBackend()
    return RemoteInputBackend()


class PocketRemoteServer:
    """Manages authenticated LAN Pocket Remote TCP session & safe OS input synthesis."""

    def __init__(
        self,
        auth_manager: DisplayAuthManager,
        config: PocketRemoteConfig,
        input_backend: Optional[RemoteInputBackend] = None,
        is_mouse_bridge_captured: Optional[Callable[[], bool]] = None,
        bind_host: str = "0.0.0.0",
    ) -> None:
        self._auth = auth_manager
        self._cfg = config
        self._input = input_backend if input_backend is not None else create_remote_input_backend()
        self._is_mb_captured = is_mouse_bridge_captured
        self._bind_host = bind_host

        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._listen_sock: Optional[socket.socket] = None
        self._accept_thread: Optional[threading.Thread] = None

        self._active_sock: Optional[socket.socket] = None
        self._active_device_id: str = ""
        self._active_device_name: str = ""
        self._active_ip: str = ""
        self._active_session_id: str = ""
        self._active_last_rx: float = 0.0

        self._moves_rx: int = 0
        self._clicks_rx: int = 0
        self._scrolls_rx: int = 0
        self._keys_rx: int = 0
        self._dropped_seq: int = 0
        self._blocked_mb: int = 0

        # Ensure immediate disconnect + release_all if active device is revoked or loses remote_input
        self._auth.registry.register_revoke_callback(self.disconnect_device)

    @property
    def enabled(self) -> bool:
        return bool(self._cfg.enabled and self._input.available)

    @property
    def port(self) -> int:
        if self._listen_sock is not None:
            try:
                return int(self._listen_sock.getsockname()[1])
            except OSError:
                pass
        return self._cfg.port

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._cfg.enabled,
                "backend_available": self._input.available,
                "port": self.port,
                "connected": self._active_sock is not None,
                "device_id": self._active_device_id,
                "device_name": self._active_device_name,
                "client_ip": self._active_ip,
                "moves_rx": self._moves_rx,
                "clicks_rx": self._clicks_rx,
                "scrolls_rx": self._scrolls_rx,
                "keys_rx": self._keys_rx,
                "dropped_seq": self._dropped_seq,
                "blocked_by_mouse_bridge": self._blocked_mb,
            }

    def start(self) -> bool:
        if not self._cfg.enabled:
            logger.info("Pocket Remote disabled by configuration.")
            return False
        if not self._input.available:
            logger.info("Pocket Remote input backend unavailable on this platform.")
            return False

        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((self._bind_host, self._cfg.port))
            srv.listen(4)
            srv.settimeout(0.5)
            self._listen_sock = srv
        except OSError as exc:
            logger.error("Failed to start Pocket Remote TCP server on port %d: %s", self._cfg.port, exc)
            return False

        self._stop_event.clear()
        self._accept_thread = threading.Thread(
            target=self._accept_loop, name="carddeck-pr-accept", daemon=True
        )
        self._accept_thread.start()
        logger.info("Pocket Remote ready (LAN-only, authenticated TCP :%d)", self.port)
        return True

    def stop(self) -> None:
        self._stop_event.set()
        self._close_active_session("server stop")
        if self._listen_sock is not None:
            try:
                self._listen_sock.close()
            except OSError:
                pass
            self._listen_sock = None
        if self._accept_thread is not None:
            self._accept_thread.join(timeout=2.0)
            self._accept_thread = None
        self._input.release_all()

    def disconnect_device(self, device_id: str) -> None:
        with self._lock:
            matches = self._active_device_id == device_id
        if matches:
            logger.info("Disconnecting Pocket Remote session for revoked/unauthorized device %s", device_id)
            self._close_active_session("revoked")

    def _close_active_session(self, reason: str, expected_sock: Optional[socket.socket] = None) -> None:
        sock: Optional[socket.socket] = None
        dev_name = ""
        with self._lock:
            if expected_sock is not None and self._active_sock is not expected_sock:
                return
            sock = self._active_sock
            dev_name = self._active_device_name
            self._active_sock = None
            self._active_device_id = ""
            self._active_device_name = ""
            self._active_ip = ""
            self._active_session_id = ""
        self._input.release_all()
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
            logger.info("Pocket Remote disconnected (%s): %s", dev_name or "client", reason)

    def _accept_loop(self) -> None:
        while not self._stop_event.is_set() and self._listen_sock is not None:
            try:
                conn, addr = self._listen_sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break

            client_ip = str(addr[0]) if addr else ""
            if not is_local_network_ip(client_ip):
                try:
                    conn.close()
                except OSError:
                    pass
                continue

            t = threading.Thread(
                target=self._handle_client,
                args=(conn, client_ip),
                name="carddeck-pr-client",
                daemon=True,
            )
            t.start()

    def _send_line(self, sock: socket.socket, text: str) -> bool:
        try:
            sock.sendall(text.encode("ascii"))
            return True
        except OSError:
            return False

    def _handle_client(self, conn: socket.socket, client_ip: str) -> None:
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.settimeout(3.0)
            auth_line = self._readline(conn)
            if not auth_line or not auth_line.startswith("AUTH "):
                self._send_line(conn, "ERR AUTH_REQUIRED\n")
                conn.close()
                return

            candidate = auth_line[5:].strip()
            dev = self._auth.authenticate_token(candidate, client_ip=client_ip)
            if dev is None:
                logger.warning("Pocket Remote rejected unauthorized client from %s", client_ip)
                self._send_line(conn, "ERR UNAUTHORIZED\n")
                conn.close()
                return

            if not dev.has_permission("remote_input"):
                logger.warning(
                    "Pocket Remote denied for device '%s' (%s): remote_input not authorized",
                    dev.name,
                    dev.device_id,
                )
                self._send_line(conn, "ERR FORBIDDEN_REMOTE\n")
                conn.close()
                return

            prev_sock: Optional[socket.socket] = None
            with self._lock:
                if self._active_sock is not None:
                    if self._active_device_id != dev.device_id:
                        self._send_line(conn, "ERR BUSY\n")
                        conn.close()
                        return
                    prev_sock = self._active_sock
                session_id = secrets.token_hex(6)
                self._active_sock = conn
                self._active_device_id = dev.device_id
                self._active_device_name = dev.name
                self._active_ip = client_ip
                self._active_session_id = session_id
                self._active_last_rx = time.monotonic()

            if prev_sock is not None:
                self._input.release_all()
                try:
                    prev_sock.close()
                except OSError:
                    pass

            self._send_line(conn, f"OK {session_id} {dev.device_id}\n")
            logger.info("Pocket Remote authenticated: %s (%s) from %s", dev.name, dev.device_id, client_ip)

            self._session_loop(conn, dev.device_id)
        except Exception as exc:
            logger.debug("Pocket Remote client loop ended: %s", exc)
            try:
                conn.close()
            except OSError:
                pass
            self._close_active_session("client error", expected_sock=conn)

    def _session_loop(self, conn: socket.socket, device_id: str) -> None:
        conn.settimeout(0.5)
        buf = b""
        last_seq = -1
        tokens = self._cfg.burst_events
        last_refill = time.monotonic()
        last_rx = time.monotonic()

        try:
            while not self._stop_event.is_set():
                with self._lock:
                    if self._active_sock is not conn:
                        return
                now = time.monotonic()
                if (now - last_rx) > self._cfg.heartbeat_timeout_s:
                    self._close_active_session("heartbeat timeout", expected_sock=conn)
                    return

                try:
                    chunk = conn.recv(1024)
                except socket.timeout:
                    continue
                except OSError:
                    break

                if not chunk:
                    break

                last_rx = time.monotonic()
                buf += chunk
                if len(buf) > 4096:
                    buf = buf[-2048:]

                while b"\n" in buf:
                    raw_line, buf = buf.split(b"\n", 1)
                    if len(raw_line) > MAX_LINE_BYTES:
                        continue
                    line = raw_line.decode("ascii", errors="ignore").strip()
                    if not line:
                        continue

                    # Rate limit refill
                    t_now = time.monotonic()
                    tokens = min(
                        self._cfg.burst_events,
                        tokens + max(0.0, t_now - last_refill) * self._cfg.max_events_per_sec,
                    )
                    last_refill = t_now

                    # Always allow heartbeat P and emergency release R even if burst is exhausted
                    parts = line.split(" ")
                    cmd = parts[0]
                    if cmd not in ("P", "R"):
                        if tokens < 1.0:
                            continue
                        tokens -= 1.0

                    if len(parts) < 2:
                        continue
                    try:
                        seq = int(parts[1])
                    except ValueError:
                        continue

                    if seq <= last_seq:
                        with self._lock:
                            self._dropped_seq += 1
                        continue
                    last_seq = seq

                    # Re-verify device permission still intact (fast in-memory check)
                    dev = self._auth.registry.get_device(device_id)
                    if dev is not None and (dev.revoked or not dev.has_permission("remote_input")):
                        self._send_line(conn, "ERR REVOKED\n")
                        self._close_active_session("permission revoked", expected_sock=conn)
                        return

                    self._dispatch_command(conn, cmd, parts)
        finally:
            self._close_active_session("connection closed", expected_sock=conn)

    def _is_mouse_blocked(self) -> bool:
        if self._is_mb_captured is None:
            return False
        try:
            return bool(self._is_mb_captured())
        except Exception:
            return False

    def _dispatch_command(self, conn: socket.socket, cmd: str, parts: list[str]) -> None:
        if cmd == "P":
            self._send_line(conn, f"A {parts[1]}\n")
            return

        if cmd == "R":
            self._input.release_all()
            return

        if cmd in ("M", "B", "C", "W"):
            if self._is_mouse_blocked():
                self._input.release_all()
                with self._lock:
                    self._blocked_mb += 1
                self._send_line(conn, "BUSY\n")
                return

        if cmd == "M" and len(parts) == 4:
            try:
                dx = int(parts[2])
                dy = int(parts[3])
            except ValueError:
                return
            if self._input.move_relative(dx, dy):
                with self._lock:
                    self._moves_rx += 1
            return

        if cmd == "B" and len(parts) == 4:
            btn = _BUTTON_MAP.get(parts[2].upper())
            st = parts[3].upper()
            if btn and st in ("D", "U"):
                if self._input.mouse_button(btn, st == "D"):
                    with self._lock:
                        self._clicks_rx += 1
            return

        if cmd == "C" and len(parts) == 3:
            btn = _BUTTON_MAP.get(parts[2].upper())
            if btn:
                if self._input.mouse_click(btn):
                    with self._lock:
                        self._clicks_rx += 1
            return

        if cmd == "W" and len(parts) == 4:
            try:
                dx = int(parts[2])
                dy = int(parts[3])
            except ValueError:
                return
            if self._input.scroll(dx, dy):
                with self._lock:
                    self._scrolls_rx += 1
            return

        if cmd == "K" and len(parts) == 4:
            key_name = parts[2].strip().lower()
            mode = parts[3].upper()
            if mode == "P":
                ok = self._input.send_key(key_name, None)
            elif mode == "D":
                ok = self._input.send_key(key_name, True)
            elif mode == "U":
                ok = self._input.send_key(key_name, False)
            else:
                ok = False
            if ok:
                with self._lock:
                    self._keys_rx += 1
            return

        if cmd == "T" and len(parts) == 3:
            # Base64 UTF-8 text; NEVER log or store the decoded text!
            b64 = parts[2].strip()
            if len(b64) > 256:
                return
            try:
                raw_bytes = base64.b64decode(b64.encode("ascii"), validate=True)
                if not raw_bytes or len(raw_bytes) > MAX_TEXT_BYTES:
                    return
                text = raw_bytes.decode("utf-8", errors="ignore")
            except Exception:
                return
            if text and self._input.send_text(text):
                with self._lock:
                    self._keys_rx += 1
            return

    @staticmethod
    def _readline(sock: socket.socket) -> str:
        data = b""
        while len(data) < MAX_LINE_BYTES:
            try:
                ch = sock.recv(1)
            except OSError:
                return ""
            if not ch:
                return ""
            if ch == b"\n":
                break
            data += ch
        return data.decode("ascii", errors="ignore").strip()
