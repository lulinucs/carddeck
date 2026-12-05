"""Integration & regression tests for CardDeck Pocket, Multi-Device Registry, and Pocket Remote."""

from __future__ import annotations

import base64
import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion"))

from carddeck_companion.backends.base import RemoteInputBackend
from carddeck_companion.pocket_remote import PocketRemoteConfig, PocketRemoteServer
from carddeck_companion.remote_display import DisplayAuthManager, RemoteDisplayServer, SharedDisplayState


class _MockRemoteInput(RemoteInputBackend):
    def __init__(self) -> None:
        self.events: list[tuple] = []
        self.release_calls = 0

    @property
    def available(self) -> bool:
        return True

    def move_relative(self, dx: int, dy: int) -> bool:
        self.events.append(("move", dx, dy))
        return True

    def mouse_button(self, button: str, down: bool) -> bool:
        self.events.append(("btn", button, down))
        return True

    def scroll(self, dx: int, dy: int) -> bool:
        self.events.append(("scroll", dx, dy))
        return True

    def send_text(self, text: str) -> bool:
        self.events.append(("text", text))
        return True

    def send_key(self, key_name: str, down=None) -> bool:
        self.events.append(("key", key_name, down))
        return True

    def release_all(self) -> None:
        self.release_calls += 1


class PocketEcosystemTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.cfg_dir = Path(self._tmp.name)
        self.auth = DisplayAuthManager(self.cfg_dir)
        self.state = SharedDisplayState(os_name="windows", http_port=0, config_dir=self.cfg_dir)
        self.mock_input = _MockRemoteInput()
        self.mb_captured = False

        self.pocket_srv = PocketRemoteServer(
            auth_manager=self.auth,
            config=PocketRemoteConfig(enabled=True, port=0, heartbeat_timeout_s=2.5),
            input_backend=self.mock_input,
            is_mouse_bridge_captured=lambda: self.mb_captured,
            bind_host="127.0.0.1",
        )
        self.assertTrue(self.pocket_srv.start())

        self.executed_actions: list[tuple] = []

        def _action_handler(action: str, body: dict):
            self.executed_actions.append((action, body))
            if action == "master_vol_set":
                self.state.update_master_audio(int(body["level"]), False)
                return (True, f"VOL {body['level']}%", 200)
            return (True, "OK", 200)

        self.http_srv = RemoteDisplayServer(
            state=self.state,
            http_port=0,
            discovery_port=0,
            bind_host="127.0.0.1",
            action_handler=_action_handler,
            auth_manager=self.auth,
            pocket_remote_stats_provider=self.pocket_srv.get_stats,
        )
        self.assertTrue(self.http_srv.start())
        self.base = f"http://127.0.0.1:{self.http_srv.port}"

    def tearDown(self) -> None:
        self.http_srv.stop()
        self.pocket_srv.stop()
        self._tmp.cleanup()

    def _http_json(self, method: str, path: str, body=None, headers=None):
        hdrs = dict(headers or {})
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            hdrs["Content-Type"] = "application/json"
        req = Request(self.base + path, data=data, headers=hdrs, method=method)
        try:
            with urlopen(req, timeout=4) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8")), dict(resp.headers)
        except HTTPError as err:
            raw = err.read().decode("utf-8", errors="ignore")
            try:
                parsed = json.loads(raw)
            except Exception:
                parsed = {"raw": raw}
            return err.code, parsed, dict(err.headers)

    def test_pocket_routes_and_studio_coexistence(self) -> None:
        for path, needle in (
            ("/", "CardDeck"),
            ("/pocket", "CardDeck Pocket"),
            ("/pocket/style.css", ".touchpad-area"),
            ("/pocket/app.js", "CardDeckPocket"),
        ):
            with urlopen(self.base + path, timeout=4) as resp:
                self.assertEqual(resp.status, 200)
                text = resp.read().decode("utf-8")
                self.assertIn(needle, text)

        st, health, _ = self._http_json("GET", "/api/health")
        self.assertEqual(st, 200)
        self.assertEqual(health["pocket_url"], "/pocket")
        self.assertEqual(health["pocket_remote_port"], self.pocket_srv.port)

    def test_pin_pairing_per_device_prefs_and_revocation(self) -> None:
        # 1. Generate single-use 6-digit pairing PIN via loopback admin endpoint
        st, pin_info, _ = self._http_json("POST", "/api/admin/pair", {"allow_remote": False, "profile": "pocket"})
        self.assertEqual(st, 200)
        pin = pin_info["pin"]
        self.assertEqual(len(pin), 6)

        # 2. Claim PIN from Pocket device
        st, claimed, hdrs = self._http_json(
            "POST",
            "/api/pair/claim",
            {"pin": pin, "name": "Motorola Edge 60 Fusion", "device_type": "smartphone", "profile": "pocket"},
            headers={"X-CardDeck-Requested-With": "CardDeckUI"},
        )
        self.assertEqual(st, 200)
        self.assertTrue(claimed["ok"])
        dev_id = claimed["device_id"]
        dev_token = claimed["token"]
        self.assertIn("carddeck_sid=", hdrs.get("Set-Cookie", ""))

        # 3. Single-use PIN cannot be reused
        st2, _, _ = self._http_json(
            "POST",
            "/api/pair/claim",
            {"pin": pin, "name": "Attacker"},
            headers={"X-CardDeck-Requested-With": "CardDeckUI"},
        )
        self.assertEqual(st2, 401)

        # 4. Pocket device executes absolute volume set & updates its own prefs without changing Studio theme
        st_cmd, resp_cmd, _ = self._http_json(
            "POST",
            "/api/cmd",
            {"action": "master_vol_set", "level": 62},
            headers={"X-CardDeck-Requested-With": "CardDeckUI", "X-CardDeck-Token": dev_token},
        )
        self.assertEqual(st_cmd, 200)
        self.assertEqual(resp_cmd["state"]["audio"]["master_vol"], 62)

        st_pref, resp_pref, _ = self._http_json(
            "POST",
            "/api/devices/prefs",
            {"theme": "light", "accent": "mint", "sensitivity": 1.8},
            headers={"X-CardDeck-Requested-With": "CardDeckUI", "X-CardDeck-Token": dev_token},
        )
        self.assertEqual(st_pref, 200)
        self.assertEqual(resp_pref["prefs"]["theme"], "light")
        # Studio global theme remains untouched ("dark")
        self.assertEqual(self.state.get_state_payload()["display"]["theme"], "dark")

        # 5. Legacy Genesis token still works simultaneously
        st_leg, _, _ = self._http_json(
            "POST",
            "/api/cmd",
            {"action": "master_vol_set", "level": 50},
            headers={"X-CardDeck-Requested-With": "CardDeckUI", "X-CardDeck-Token": self.auth.token},
        )
        self.assertEqual(st_leg, 200)

        # 6. Revoke Pocket device -> immediately rejected (401), while Genesis legacy still succeeds
        st_rev, _, _ = self._http_json("POST", "/api/admin/devices/revoke", {"device_id": dev_id})
        self.assertEqual(st_rev, 200)

        st_after, _, _ = self._http_json(
            "POST",
            "/api/cmd",
            {"action": "master_vol_set", "level": 10},
            headers={"X-CardDeck-Requested-With": "CardDeckUI", "X-CardDeck-Token": dev_token},
        )
        self.assertEqual(st_after, 401)

        st_leg2, _, _ = self._http_json(
            "POST",
            "/api/cmd",
            {"action": "master_vol_set", "level": 55},
            headers={"X-CardDeck-Requested-With": "CardDeckUI", "X-CardDeck-Token": self.auth.token},
        )
        self.assertEqual(st_leg2, 200)

    def test_pocket_remote_auth_input_replay_and_mouse_bridge_arbitration(self) -> None:
        # Provision two Pocket devices: dev1 without remote_input, dev2 with remote_input
        dev1, tok1 = self.auth.registry.provision_device("Phone 1", allow_remote=False)
        dev2, tok2 = self.auth.registry.provision_device("Phone 2", allow_remote=True)

        # Unauthorized random token -> ERR UNAUTHORIZED
        with socket.create_connection(("127.0.0.1", self.pocket_srv.port), timeout=3) as s:
            s.sendall(b"AUTH invalidtoken00000000000000\n")
            self.assertTrue(s.recv(128).decode("ascii").startswith("ERR UNAUTHORIZED"))

        # Valid device WITHOUT remote_input permission -> ERR FORBIDDEN_REMOTE
        with socket.create_connection(("127.0.0.1", self.pocket_srv.port), timeout=3) as s:
            s.sendall(f"AUTH {tok1}\n".encode("ascii"))
            self.assertTrue(s.recv(128).decode("ascii").startswith("ERR FORBIDDEN_REMOTE"))

        # Authorized device WITH remote_input -> OK + full touchpad/keyboard flow
        s2 = socket.create_connection(("127.0.0.1", self.pocket_srv.port), timeout=3)
        try:
            s2.sendall(f"AUTH {tok2}\n".encode("ascii"))
            ok_line = s2.recv(128).decode("ascii")
            self.assertTrue(ok_line.startswith("OK "))

            # Second device attempting to connect while dev2 holds session -> ERR BUSY
            self.auth.registry.set_permissions(dev1.device_id, remote_input=True)
            with socket.create_connection(("127.0.0.1", self.pocket_srv.port), timeout=3) as s_busy:
                s_busy.sendall(f"AUTH {tok1}\n".encode("ascii"))
                self.assertTrue(s_busy.recv(128).decode("ascii").startswith("ERR BUSY"))

            # Move, replay duplicate seq (must be dropped!), click, scroll, Unicode PT-BR text, special key
            pt_text_b64 = base64.b64encode("Olá, ação & coração!".encode("utf-8")).decode("ascii")
            payload = (
                "M 1 12 -8\n"
                "M 1 99 99\n"       # duplicate seq -> dropped
                "C 2 L\n"
                "W 3 0 -120\n"
                f"T 4 {pt_text_b64}\n"
                "K 5 enter P\n"
                "P 6\n"
            )
            s2.sendall(payload.encode("ascii"))
            ack = s2.recv(128).decode("ascii")
            self.assertIn("A 6", ack)

            self.assertIn(("move", 12, -8), self.mock_input.events)
            self.assertNotIn(("move", 99, 99), self.mock_input.events)
            self.assertIn(("btn", "left", True), self.mock_input.events)
            self.assertIn(("btn", "left", False), self.mock_input.events)
            self.assertIn(("scroll", 0, -120), self.mock_input.events)
            self.assertIn(("text", "Olá, ação & coração!"), self.mock_input.events)
            self.assertIn(("key", "enter", None), self.mock_input.events)

            # Arbitration with Mouse Bridge: while Genesis holds physical mouse, Pocket mouse moves are blocked
            self.mb_captured = True
            prev_len = len(self.mock_input.events)
            s2.sendall(b"M 7 25 25\n")
            busy_resp = s2.recv(128).decode("ascii")
            self.assertIn("BUSY", busy_resp)
            self.assertEqual(len(self.mock_input.events), prev_len)
            self.mb_captured = False

            # Revoking dev2 drops active TCP session and triggers release_all()
            prev_rel = self.mock_input.release_calls
            self.auth.registry.revoke_device(dev2.device_id)
            time.sleep(0.2)
            self.assertGreater(self.mock_input.release_calls, prev_rel)
            self.assertFalse(self.pocket_srv.get_stats()["connected"])
        finally:
            s2.close()


if __name__ == "__main__":
    unittest.main()
