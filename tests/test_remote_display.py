"""Unit tests for CardDeck Remote Display HTTP server, LAN ACL, and state controls."""

import json
import socket
import sys
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion"))

from carddeck_companion.remote_display import (  # noqa: E402
    DISCOVERY_MAGIC,
    RemoteDisplayServer,
    SharedDisplayState,
    is_local_network_ip,
)


class RemoteDisplayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = SharedDisplayState(os_name="windows", http_port=0)
        self.state.set_device_connection(True, "BLE GATT", "M5Cardputer", "0.5.0")
        self.state.update_audio_media(
            master_vol=64,
            master_mute=False,
            apps=[{"id": "firefox.exe", "name": "Firefox", "vol": 80, "mute": False, "pin": True}],
            now_playing={"st": "PLAY", "title": "Time", "artist": "Pink Floyd", "app": "Spotify"},
        )
        self.state.update_macros([{"name": "QUICK", "items": [{"id": "mic_mute", "lbl": "MIC MUTE"}]}])
        self.state.update_telemetry({"cpu": 22, "gpu": 15, "ram": 51, "ram_u": 16.0, "ram_t": 32.0, "ctemp": -1, "gtemp": 44, "rx": 120, "tx": 20, "disk_f": 100, "disk_p": 70, "up": 7200, "top": [{"n": "firefox", "c": 5, "m": 900}]})

        self.server = RemoteDisplayServer(self.state, bind_host="127.0.0.1", http_port=0, discovery_port=0)
        self.assertTrue(self.server.start())
        self.base_url = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self) -> None:
        self.server.stop()

    def test_lan_ip_filter(self) -> None:
        self.assertTrue(is_local_network_ip("127.0.0.1"))
        self.assertTrue(is_local_network_ip("192.168.0.27"))
        self.assertTrue(is_local_network_ip("10.0.0.5"))
        self.assertTrue(is_local_network_ip("172.16.1.4"))
        self.assertFalse(is_local_network_ip("8.8.8.8"))
        self.assertFalse(is_local_network_ip("1.1.1.1"))

    def test_endpoints_and_read_only_enforcement(self) -> None:
        with urlopen(self.base_url + "/") as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")
            self.assertIn("CARDDECK", html)
            self.assertIn("/app.js", html)

        with urlopen(self.base_url + "/api/health") as resp:
            health = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(health["ok"])
            self.assertEqual(health["service"], "carddeck-display")

        with urlopen(self.base_url + "/api/state") as resp:
            st = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(st["display"]["view_mode"], "OVERVIEW")
            self.assertEqual(st["audio"]["master_vol"], 64)
            self.assertEqual(st["media"]["title"], "Time")

        with urlopen(self.base_url + "/api/telemetry") as resp:
            tel = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(tel["sys"]["valid"])
            self.assertEqual(tel["sys"]["gpu"], 15)

        with urlopen(self.base_url + "/api/static") as resp:
            static = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(static["macros"]["pages"][0]["name"], "QUICK")

        # Read-only: POST must be rejected with 405
        req = Request(self.base_url + "/api/state", data=b"{}", method="POST")
        with self.assertRaises(HTTPError) as ctx:
            urlopen(req)
        self.assertEqual(ctx.exception.code, 405)

    def test_cardputer_display_commands(self) -> None:
        disp = self.state.apply_display_command("toggle_mode")
        self.assertEqual(disp["view_mode"], "FOLLOW")

        self.state.set_device_mode("MIXER")
        payload = self.state.get_state_payload()
        self.assertEqual(payload["display"]["active_screen"], "MIXER")

        disp = self.state.apply_display_command("toggle_blackout")
        self.assertTrue(disp["blackout"])

        disp = self.state.apply_display_command("overview")
        self.assertEqual(disp["view_mode"], "OVERVIEW")
        self.assertFalse(disp["blackout"])


if __name__ == "__main__":
    unittest.main()
