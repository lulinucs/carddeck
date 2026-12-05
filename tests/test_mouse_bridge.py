"""Unit tests for CardDeck Mouse Bridge (Stage 1: Manual Hotkey MVP).

Covers: disabled-by-default config, token authentication, coalesced cursor movement,
ordered click delivery, emergency release, heartbeat timeout auto-release, and
disconnect/pause safety release.
"""

import socket
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion"))

from carddeck_companion.backends.base import MouseCaptureBackend  # noqa: E402
from carddeck_companion.mouse_bridge import MouseBridgeConfig, MouseBridgeServer  # noqa: E402
from carddeck_companion.remote_display import DisplayAuthManager  # noqa: E402


class _FakeMouseCapture(MouseCaptureBackend):
    def __init__(self) -> None:
        self._captured = False
        self.started = False
        self.history: List[bool] = []

    @property
    def available(self) -> bool:
        return True

    @property
    def is_captured(self) -> bool:
        return self._captured

    def start(self, on_toggle: Any, on_emergency_release: Any, on_move_delta: Any, on_button: Any) -> bool:
        self.started = True
        return True

    def set_captured(self, captured: bool) -> bool:
        self._captured = captured
        self.history.append(captured)
        return True

    def stop(self) -> None:
        self._captured = False
        self.started = False


def _read_lines_until(sock: socket.socket, timeout_s: float = 0.6) -> List[str]:
    sock.settimeout(timeout_s)
    buf = bytearray()
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            chunk = sock.recv(1024)
            if not chunk:
                break
            buf.extend(chunk)
        except socket.timeout:
            break
    return [line.strip() for line in buf.decode("ascii", errors="ignore").splitlines() if line.strip()]


class MouseBridgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_dir = Path(self.tmp.name)
        self.auth = DisplayAuthManager(self.cfg_dir)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_disabled_by_default(self) -> None:
        cfg = MouseBridgeConfig.load(self.cfg_dir, force_enable=False)
        self.assertFalse(cfg.enabled)
        fake = _FakeMouseCapture()
        srv = MouseBridgeServer(self.auth, cfg, capture_backend=fake, bind_host="127.0.0.1")
        self.assertFalse(srv.start())
        self.assertFalse(fake.started)

    def test_auth_rejection_and_toggle_without_tablet(self) -> None:
        cfg = MouseBridgeConfig(enabled=True, port=0, max_hz=30, heartbeat_timeout_s=2.0)
        fake = _FakeMouseCapture()
        srv = MouseBridgeServer(self.auth, cfg, capture_backend=fake, bind_host="127.0.0.1")
        self.assertTrue(srv.start())
        try:
            # Toggle with NO tablet connected must NOT trap PC mouse
            self.assertFalse(srv.toggle_capture())
            self.assertFalse(fake.is_captured)

            # Wrong auth token must be rejected
            bad = socket.create_connection(("127.0.0.1", srv.port), timeout=2.0)
            bad.sendall(b"AUTH invalid_wrong_token_123456\n")
            resp = bad.recv(128).decode("ascii", errors="ignore").strip()
            bad.close()
            self.assertTrue(resp.startswith("ERR"))
            self.assertFalse(srv.is_connected)
        finally:
            srv.stop()

    def test_authenticated_coalesced_moves_clicks_and_release(self) -> None:
        cfg = MouseBridgeConfig(enabled=True, port=0, max_hz=30, heartbeat_timeout_s=3.0)
        fake = _FakeMouseCapture()
        srv = MouseBridgeServer(self.auth, cfg, capture_backend=fake, bind_host="127.0.0.1")
        self.assertTrue(srv.start())
        client = socket.create_connection(("127.0.0.1", srv.port), timeout=2.0)
        try:
            client.sendall(f"AUTH {self.auth.token}\n".encode("ascii"))
            ok_line = client.recv(128).decode("ascii").strip()
            self.assertTrue(ok_line.startswith("OK "))
            time.sleep(0.05)
            self.assertTrue(srv.is_connected)

            # Activate capture
            self.assertTrue(srv.toggle_capture())
            self.assertTrue(fake.is_captured)

            # Blast 40 rapid move deltas -> must coalesce without piling up 40 packets
            for _ in range(40):
                srv.on_move_delta(10, -5)
            time.sleep(0.08)

            # Send ordered left click
            srv.on_button("down")
            srv.on_button("up")
            time.sleep(0.08)

            # Emergency release must unhook PC mouse & emit X
            srv.emergency_release()
            self.assertFalse(fake.is_captured)
            self.assertFalse(srv.is_captured)

            lines = _read_lines_until(client, timeout_s=0.3)
            kinds = [ln.split(" ")[0] for ln in lines]
            self.assertIn("E", kinds)
            self.assertIn("M", kinds)
            self.assertLessEqual(kinds.count("M"), 5)  # Coalesced!
            self.assertIn("D", kinds)
            self.assertIn("U", kinds)
            self.assertLess(kinds.index("D"), kinds.index("U"))  # Strict order preserved
            self.assertIn("X", kinds)

            # Re-enter capture, then simulate tablet focus loss ('R') -> auto release
            self.assertTrue(srv.toggle_capture())
            self.assertTrue(fake.is_captured)
            client.sendall(b"R\n")
            time.sleep(0.15)
            self.assertFalse(fake.is_captured)
        finally:
            client.close()
            srv.stop()

    def test_heartbeat_timeout_and_disconnect_release_mouse(self) -> None:
        cfg = MouseBridgeConfig(enabled=True, port=0, max_hz=30, heartbeat_timeout_s=0.6)
        fake = _FakeMouseCapture()
        srv = MouseBridgeServer(self.auth, cfg, capture_backend=fake, bind_host="127.0.0.1")
        self.assertTrue(srv.start())
        client = socket.create_connection(("127.0.0.1", srv.port), timeout=2.0)
        try:
            client.sendall(f"AUTH {self.auth.token}\n".encode("ascii"))
            self.assertTrue(client.recv(128).decode("ascii").startswith("OK "))
            time.sleep(0.05)

            self.assertTrue(srv.toggle_capture())
            self.assertTrue(fake.is_captured)

            # Do NOT answer heartbeats -> watchdog must auto-release within ~0.9s
            time.sleep(1.0)
            self.assertFalse(fake.is_captured)
            self.assertFalse(srv.is_connected)
        finally:
            client.close()
            srv.stop()


if __name__ == "__main__":
    unittest.main()
