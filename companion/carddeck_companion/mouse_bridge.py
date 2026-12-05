"""Low-latency authenticated LAN Mouse Bridge server (PC -> Genesis Tablet).

Stage 1 (Manual Hotkey MVP):
- Isolated, optional, disabled by default until validated (config/mouse_bridge.json or --enable-mouse-bridge).
- Single persistent LAN-only TCP channel (TCP_NODELAY=1, default port 47323) initiated by the
  authenticated Genesis tablet using its USB-ADB-provisioned token (AUTH <token>).
- Coalesces physical mouse moves in RAM (zero queue buildup, default 30 Hz adjustable 15..60 Hz).
- Delivers left-click DOWN/UP events immediately with monotonic sequence numbers & exact coords.
- Bidirectional heartbeat + local watchdog automatically release PC mouse on any disconnect,
  Wi-Fi drop, heartbeat timeout, PC suspend, companion exit, or emergency hotkey (Ctrl+Alt+Esc).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import json
import logging
from pathlib import Path
import secrets
import socket
import sys
import threading
import time
from typing import Any, Deque, Dict, Optional, Tuple

from .backends.base import MouseCaptureBackend
from .remote_display import DisplayAuthManager, is_local_network_ip

logger = logging.getLogger("carddeck.mouse_bridge")

DEFAULT_MOUSE_BRIDGE_PORT = 47323
REF_TABLET_WIDTH = 1280.0
REF_TABLET_HEIGHT = 800.0
HEARTBEAT_INTERVAL_S = 1.0


@dataclass
class MouseBridgeConfig:
    enabled: bool = False
    port: int = DEFAULT_MOUSE_BRIDGE_PORT
    toggle_hotkey: str = "ctrl+alt+g"
    emergency_hotkey: str = "ctrl+alt+escape"
    max_hz: int = 30
    sensitivity: float = 1.0
    heartbeat_timeout_s: float = 2.5

    @classmethod
    def load(cls, config_dir: Optional[Path], force_enable: bool = False) -> "MouseBridgeConfig":
        cfg = cls()
        if config_dir is not None:
            path = config_dir / "mouse_bridge.json"
            if path.exists():
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(raw, dict):
                        cfg.enabled = bool(raw.get("enabled", cfg.enabled))
                        port = raw.get("port", cfg.port)
                        if isinstance(port, int) and 1024 <= port <= 65535:
                            cfg.port = port
                        if isinstance(raw.get("toggle_hotkey"), str) and raw["toggle_hotkey"].strip():
                            cfg.toggle_hotkey = raw["toggle_hotkey"].strip()
                        if isinstance(raw.get("emergency_hotkey"), str) and raw["emergency_hotkey"].strip():
                            cfg.emergency_hotkey = raw["emergency_hotkey"].strip()
                        hz = raw.get("max_hz", cfg.max_hz)
                        if isinstance(hz, (int, float)):
                            cfg.max_hz = max(15, min(60, int(hz)))
                        sens = raw.get("sensitivity", cfg.sensitivity)
                        if isinstance(sens, (int, float)) and 0.2 <= float(sens) <= 4.0:
                            cfg.sensitivity = float(sens)
                        hb = raw.get("heartbeat_timeout_s", cfg.heartbeat_timeout_s)
                        if isinstance(hb, (int, float)) and 1.5 <= float(hb) <= 10.0:
                            cfg.heartbeat_timeout_s = float(hb)
                except Exception as exc:
                    logger.warning("Failed to parse %s (using defaults): %s", path, exc)
        if force_enable:
            cfg.enabled = True
        return cfg


def create_mouse_capture_backend(cfg: MouseBridgeConfig) -> MouseCaptureBackend:
    if sys.platform == "win32":
        from .backends.windows.mouse_capture import WindowsMouseCaptureBackend

        return WindowsMouseCaptureBackend(
            toggle_hotkey=cfg.toggle_hotkey,
            emergency_hotkey=cfg.emergency_hotkey,
        )
    if sys.platform.startswith("linux"):
        from .backends.linux.mouse_capture import LinuxMouseCaptureBackend

        return LinuxMouseCaptureBackend(
            toggle_hotkey=cfg.toggle_hotkey,
            emergency_hotkey=cfg.emergency_hotkey,
        )
    return MouseCaptureBackend()


class MouseBridgeServer:
    """Manages authenticated LAN tablet connection, coalesced cursor stream, and safe capture."""

    def __init__(
        self,
        auth_manager: DisplayAuthManager,
        config: MouseBridgeConfig,
        capture_backend: Optional[MouseCaptureBackend] = None,
        bind_host: str = "0.0.0.0",
    ) -> None:
        self._auth = auth_manager
        self._cfg = config
        self._bind_host = bind_host
        self._capture = (
            capture_backend if capture_backend is not None else create_mouse_capture_backend(config)
        )

        self._stop_event = threading.Event()
        self._wake_sender = threading.Event()
        self._lock = threading.Lock()

        self._listen_sock: Optional[socket.socket] = None
        self._client_sock: Optional[socket.socket] = None
        self._client_addr: str = ""
        self._session_id: str = ""
        self._last_ack_ts: float = 0.0
        self._last_ping_ts: float = 0.0
        self._ping_sent_map: Dict[int, float] = {}
        self._last_rtt_ms: float = -1.0

        self._captured: bool = False
        self._vx: float = 0.5
        self._vy: float = 0.5
        self._move_dirty: bool = False
        self._click_queue: Deque[Tuple[str, int, int]] = deque(maxlen=16)
        self._seq: int = 0

        self._moves_sent: int = 0
        self._clicks_sent: int = 0
        self._bytes_sent: int = 0

        self._accept_thread: Optional[threading.Thread] = None
        self._sender_thread: Optional[threading.Thread] = None

    @property
    def enabled(self) -> bool:
        return self._cfg.enabled

    @property
    def port(self) -> int:
        if self._listen_sock is not None:
            try:
                return int(self._listen_sock.getsockname()[1])
            except OSError:
                pass
        return self._cfg.port

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return self._client_sock is not None

    @property
    def is_captured(self) -> bool:
        with self._lock:
            return self._captured

    def get_stats(self) -> Dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._cfg.enabled,
                "port": self.port,
                "connected": self._client_sock is not None,
                "client_ip": self._client_addr,
                "captured": self._captured,
                "max_hz": self._cfg.max_hz,
                "toggle_hotkey": self._cfg.toggle_hotkey,
                "emergency_hotkey": self._cfg.emergency_hotkey,
                "moves_sent": self._moves_sent,
                "clicks_sent": self._clicks_sent,
                "bytes_sent": self._bytes_sent,
                "last_rtt_ms": round(self._last_rtt_ms, 1) if self._last_rtt_ms >= 0 else -1,
            }

    def start(self) -> bool:
        if not self._cfg.enabled:
            logger.debug("Mouse Bridge disabled (set enabled=true in config/mouse_bridge.json or --enable-mouse-bridge)")
            return False

        try:
            srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            srv.bind((self._bind_host, self._cfg.port))
            srv.listen(4)
            srv.settimeout(0.5)
            self._listen_sock = srv
        except OSError as exc:
            logger.error("Failed to start Mouse Bridge TCP server on port %d: %s", self._cfg.port, exc)
            return False

        self._stop_event.clear()
        self._accept_thread = threading.Thread(target=self._accept_loop, name="carddeck-mb-accept", daemon=True)
        self._sender_thread = threading.Thread(target=self._sender_loop, name="carddeck-mb-send", daemon=True)
        self._accept_thread.start()
        self._sender_thread.start()

        if self._capture.available:
            ok = self._capture.start(
                on_toggle=self.toggle_capture,
                on_emergency_release=self.emergency_release,
                on_move_delta=self.on_move_delta,
                on_button=self.on_button,
            )
            if not ok:
                logger.warning("Mouse Bridge capture backend did not register global hotkeys.")
            else:
                active_toggle = getattr(self._capture, "active_toggle_hotkey", "")
                active_emerg = getattr(self._capture, "active_emergency_hotkey", "")
                if active_toggle:
                    self._cfg.toggle_hotkey = active_toggle
                if active_emerg:
                    self._cfg.emergency_hotkey = active_emerg
        else:
            logger.info("Mouse Bridge TCP server running without local OS mouse capture backend.")

        logger.info(
            "Mouse Bridge ready (LAN-only, authenticated TCP :%d, %d Hz, toggle=%s, emergency=%s)",
            self.port,
            self._cfg.max_hz,
            self._cfg.toggle_hotkey,
            self._cfg.emergency_hotkey,
        )
        return True

    def stop(self) -> None:
        self._stop_event.set()
        self._wake_sender.set()
        self._release_capture_internal(notify_tablet=True)
        self._capture.stop()
        self._close_client()
        if self._listen_sock is not None:
            try:
                self._listen_sock.close()
            except OSError:
                pass
            self._listen_sock = None
        if self._accept_thread is not None:
            self._accept_thread.join(timeout=2.0)
            self._accept_thread = None
        if self._sender_thread is not None:
            self._sender_thread.join(timeout=2.0)
            self._sender_thread = None

    # ------------------------------------------------------------------
    # Capture State Machine & Safety Guards
    # ------------------------------------------------------------------

    def toggle_capture(self) -> bool:
        with self._lock:
            if self._captured:
                want_capture = False
            else:
                if self._client_sock is None:
                    logger.info("Mouse Bridge toggle ignored: no authenticated tablet connected.")
                    return False
                want_capture = True

        if want_capture:
            return self._enter_capture_internal()
        self._release_capture_internal(notify_tablet=True)
        return False

    def emergency_release(self) -> None:
        logger.info("Mouse Bridge emergency release triggered.")
        self._release_capture_internal(notify_tablet=True)

    def _enter_capture_internal(self) -> bool:
        with self._lock:
            if self._client_sock is None:
                return False
            self._captured = True
            self._move_dirty = False
            self._click_queue.clear()
            x10k = int(round(self._vx * 10000.0))
            y10k = int(round(self._vy * 10000.0))
            self._seq += 1
            seq = self._seq
            self._last_ack_ts = time.monotonic()

        self._capture.set_captured(True)
        self._send_line(f"E {seq} {x10k} {y10k}\n")
        logger.info("Mouse Bridge ACTIVE -> Genesis tablet (pos=%d,%d)", x10k, y10k)
        return True

    def _release_capture_internal(self, notify_tablet: bool = True) -> None:
        with self._lock:
            was_captured = self._captured
            self._captured = False
            self._move_dirty = False
            self._click_queue.clear()
            self._seq += 1
            seq = self._seq

        self._capture.set_captured(False)
        if was_captured and notify_tablet:
            self._send_line(f"X {seq}\n")
        if was_captured:
            logger.info("Mouse Bridge RELEASED -> PC")

    # ------------------------------------------------------------------
    # High-Frequency Non-Blocking Input Callbacks (called from WH_MOUSE_LL)
    # ------------------------------------------------------------------

    def on_move_delta(self, dx: int, dy: int) -> None:
        with self._lock:
            if not self._captured or self._client_sock is None:
                return
            nx = self._vx + (dx * self._cfg.sensitivity) / REF_TABLET_WIDTH
            ny = self._vy + (dy * self._cfg.sensitivity) / REF_TABLET_HEIGHT
            self._vx = 0.0 if nx < 0.0 else (1.0 if nx > 1.0 else nx)
            self._vy = 0.0 if ny < 0.0 else (1.0 if ny > 1.0 else ny)
            self._move_dirty = True
        self._wake_sender.set()

    def on_button(self, state: str) -> None:
        code = "D" if state == "down" else ("U" if state == "up" else "")
        if not code:
            return
        with self._lock:
            if not self._captured or self._client_sock is None:
                return
            x10k = int(round(self._vx * 10000.0))
            y10k = int(round(self._vy * 10000.0))
            self._click_queue.append((code, x10k, y10k))
        self._wake_sender.set()

    # ------------------------------------------------------------------
    # Networking (LAN-Only Authenticated TCP + Coalesced Sender + Heartbeat)
    # ------------------------------------------------------------------

    def _send_line(self, text: str) -> bool:
        raw = text.encode("ascii")
        with self._lock:
            sock = self._client_sock
        if sock is None:
            return False
        try:
            sock.sendall(raw)
            with self._lock:
                self._bytes_sent += len(raw)
            return True
        except OSError:
            self._handle_client_disconnect("send error")
            return False

    def _close_client(self) -> None:
        with self._lock:
            sock = self._client_sock
            self._client_sock = None
            self._client_addr = ""
            self._session_id = ""
            self._ping_sent_map.clear()
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass

    def _handle_client_disconnect(self, reason: str) -> None:
        had_client = False
        with self._lock:
            had_client = self._client_sock is not None
        self._release_capture_internal(notify_tablet=False)
        self._close_client()
        if had_client:
            logger.info("Mouse Bridge tablet disconnected (%s); mouse returned to PC.", reason)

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
                logger.warning("Rejected non-LAN Mouse Bridge connection from %s", client_ip)
                try:
                    conn.close()
                except OSError:
                    pass
                continue

            t = threading.Thread(
                target=self._handle_connection,
                args=(conn, client_ip),
                name="carddeck-mb-client",
                daemon=True,
            )
            t.start()

    def _handle_connection(self, conn: socket.socket, client_ip: str) -> None:
        try:
            conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            conn.settimeout(2.0)

            # Read AUTH line (strict 256-byte cap)
            buf = bytearray()
            while b"\n" not in buf and len(buf) < 256:
                chunk = conn.recv(256 - len(buf))
                if not chunk:
                    conn.close()
                    return
                buf.extend(chunk)

            line = bytes(buf).split(b"\n", 1)[0].decode("ascii", errors="ignore").strip()
            parts = line.split(" ", 1)
            if len(parts) != 2 or parts[0] != "AUTH" or not self._auth.verify_token(parts[1]):
                logger.warning("Rejected unauthorized Mouse Bridge handshake from %s", client_ip)
                try:
                    conn.sendall(b"ERR UNAUTHORIZED\n")
                except OSError:
                    pass
                conn.close()
                return

            session_id = secrets.token_hex(4)
            conn.sendall(f"OK {session_id}\n".encode("ascii"))
            conn.settimeout(0.5)

            # Replace any stale previous tablet connection cleanly
            self._release_capture_internal(notify_tablet=False)
            self._close_client()

            now = time.monotonic()
            with self._lock:
                self._client_sock = conn
                self._client_addr = client_ip
                self._session_id = session_id
                self._last_ack_ts = now
                self._last_ping_ts = now
            logger.info("Authenticated Mouse Bridge tablet connected: %s (sid=%s)", client_ip, session_id)

            # Read tablet heartbeats (A <seq>) & focus-loss release (R)
            rx_buf = bytearray()
            while not self._stop_event.is_set():
                with self._lock:
                    if self._client_sock is not conn:
                        return
                try:
                    data = conn.recv(256)
                except socket.timeout:
                    continue
                except OSError:
                    break
                if not data:
                    break

                rx_buf.extend(data)
                if len(rx_buf) > 1024:
                    rx_buf.clear()
                    continue
                while b"\n" in rx_buf:
                    nl = rx_buf.find(b"\n")
                    msg = bytes(rx_buf[:nl]).decode("ascii", errors="ignore").strip()
                    del rx_buf[: nl + 1]
                    self._process_tablet_message(msg)
        except Exception as exc:
            logger.debug("Mouse Bridge client session ended (%s): %s", client_ip, exc)
        finally:
            with self._lock:
                is_current = self._client_sock is conn
            if is_current:
                self._handle_client_disconnect("socket closed")
            else:
                try:
                    conn.close()
                except OSError:
                    pass

    def _process_tablet_message(self, msg: str) -> None:
        if not msg:
            return
        now = time.monotonic()
        if msg == "R":
            self._release_capture_internal(notify_tablet=False)
            return
        if msg.startswith("A"):
            parts = msg.split(" ")
            with self._lock:
                self._last_ack_ts = now
                if len(parts) >= 2 and parts[1].isdigit():
                    sent_ts = self._ping_sent_map.pop(int(parts[1]), None)
                    if sent_ts is not None:
                        self._last_rtt_ms = (now - sent_ts) * 1000.0
                    if len(self._ping_sent_map) > 16:
                        self._ping_sent_map.clear()

    def _sender_loop(self) -> None:
        min_move_interval = 1.0 / float(max(15, self._cfg.max_hz))
        last_move_sent = 0.0

        while not self._stop_event.is_set():
            self._wake_sender.wait(timeout=0.10)
            self._wake_sender.clear()

            now = time.monotonic()

            with self._lock:
                sock = self._client_sock
                captured = self._captured
                last_ack = self._last_ack_ts
                last_ping = self._last_ping_ts

            if sock is None:
                continue

            # Watchdog: tight timeout while actively captured (2.5s), relaxed while idle (6s)
            effective_timeout = (
                self._cfg.heartbeat_timeout_s
                if captured
                else max(6.0, self._cfg.heartbeat_timeout_s * 2.5)
            )
            if (now - last_ack) > effective_timeout:
                logger.warning(
                    "Mouse Bridge heartbeat timeout (%.1fs > %.1fs) — releasing PC mouse!",
                    now - last_ack,
                    effective_timeout,
                )
                self._handle_client_disconnect("heartbeat timeout")
                continue

            # Periodic heartbeat ping (every 1.0s)
            if (now - last_ping) >= HEARTBEAT_INTERVAL_S:
                with self._lock:
                    self._seq += 1
                    pseq = self._seq
                    self._last_ping_ts = now
                    self._ping_sent_map[pseq] = now
                if not self._send_line(f"P {pseq}\n"):
                    continue

            if not captured:
                continue

            # Flush ALL queued clicks immediately in strict order (zero coalescing loss)
            while True:
                with self._lock:
                    if not self._click_queue:
                        break
                    code, cx, cy = self._click_queue.popleft()
                    self._seq += 1
                    cseq = self._seq
                    self._move_dirty = False
                    self._clicks_sent += 1
                if not self._send_line(f"{code} {cseq} {cx} {cy}\n"):
                    break

            # Flush latest coalesced cursor move at capped frequency (default 30 Hz)
            if (now - last_move_sent) >= min_move_interval:
                move_line: Optional[str] = None
                with self._lock:
                    if self._captured and self._move_dirty:
                        mx = int(round(self._vx * 10000.0))
                        my = int(round(self._vy * 10000.0))
                        self._move_dirty = False
                        self._seq += 1
                        mseq = self._seq
                        self._moves_sent += 1
                        move_line = f"M {mseq} {mx} {my}\n"
                if move_line is not None:
                    last_move_sent = now
                    self._send_line(move_line)
