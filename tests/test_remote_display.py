"""Unit tests for CardDeck Remote Display HTTP server, authenticated control API, LAN ACL,
theme persistence, Cardputer independence, and single-instance locking.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion"))

from carddeck_companion.__main__ import SingleInstanceLock  # noqa: E402
from carddeck_companion.backends.base import (  # noqa: E402
    AudioBackend,
    MacroBackend,
    MacroResult,
    MediaBackend,
    PlatformBackend,
    PlatformCapabilities,
    TelemetryBackend,
)
from carddeck_companion.remote_display import (  # noqa: E402
    DisplayAuthManager,
    RemoteDisplayServer,
    SharedDisplayState,
    is_local_network_ip,
)
from carddeck_companion.service import CompanionService  # noqa: E402


class _FakeAudio(AudioBackend):
    def __init__(self) -> None:
        self.vol = 50
        self.mute = False
        self.apps = [{"id": "firefox.exe", "name": "Firefox", "vol": 80, "mute": False, "pin": True}]

    def get_master_state(self) -> Tuple[int, bool]:
        return (self.vol, self.mute)

    def adjust_master_volume(self, delta: int) -> None:
        self.vol = max(0, min(100, self.vol + delta))

    def toggle_master_mute(self) -> None:
        self.mute = not self.mute

    def list_apps(self) -> List[Dict[str, Any]]:
        return [dict(a) for a in self.apps]

    def adjust_app_volume(self, app_id: str, delta: int) -> None:
        for a in self.apps:
            if a["id"] == app_id:
                a["vol"] = max(0, min(100, a["vol"] + delta))

    def toggle_app_mute(self, app_id: str) -> None:
        for a in self.apps:
            if a["id"] == app_id:
                a["mute"] = not a["mute"]

    def toggle_app_pin(self, app_id: str) -> bool:
        for a in self.apps:
            if a["id"] == app_id:
                a["pin"] = not a["pin"]
                return bool(a["pin"])
        return False


class _FakeMedia(MediaBackend):
    def __init__(self) -> None:
        self.playing = True
        self.actions: List[str] = []

    def poll(self) -> Dict[str, Any]:
        return {
            "st": "PLAY" if self.playing else "PAUSE",
            "title": "Echoes",
            "artist": "Pink Floyd",
            "album": "Meddle",
            "app": "Firefox",
            "pos": 42,
            "dur": 200,
            "art_rev": 1,
        }

    def play_pause(self) -> bool:
        self.playing = not self.playing
        self.actions.append("play_pause")
        return True

    def next_track(self) -> bool:
        self.actions.append("next")
        return True

    def prev_track(self) -> bool:
        self.actions.append("prev")
        return True

    def seek_to(self, position_sec: float) -> bool:
        self.actions.append(f"seek:{int(position_sec)}")
        return True

    def get_artwork(self) -> Tuple[Optional[bytes], str, int]:
        return (b"\x89PNG\r\n\x1a\nFAKE", "image/png", 1)


class _FakeMacros(MacroBackend):
    def __init__(self) -> None:
        self.ran: List[Tuple[str, bool]] = []

    def get_rich_pages(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": "QUICK",
                "items": [
                    {"id": "mic_mute", "lbl": "MIC MUTE", "type": "mic_mute", "confirm": False},
                    {"id": "lock_pc", "lbl": "LOCK PC", "type": "lock_screen", "confirm": True},
                ],
            }
        ]

    def get_protocol_pages(self) -> List[Dict[str, Any]]:
        return [{"name": "QUICK", "items": [{"id": "mic_mute", "lbl": "MIC MUTE"}]}]

    def execute(self, macro_id: str, allow_hid: bool = True) -> MacroResult:
        if macro_id not in ("mic_mute", "lock_pc"):
            return MacroResult(False, "UNKNOWN")
        self.ran.append((macro_id, allow_hid))
        return MacroResult(True, f"OK:{macro_id}")


class _FakeTelemetry(TelemetryBackend):
    def poll(self) -> Optional[Dict[str, Any]]:
        return {
            "cpu": 15,
            "gpu": 10,
            "ram": 45,
            "ram_u": 7.2,
            "ram_t": 16.0,
            "ctemp": -1,
            "gtemp": 42,
            "rx": 50,
            "tx": 12,
            "disk_f": 80,
            "disk_p": 65,
            "up": 3600,
            "top": [{"n": "firefox", "c": 4, "m": 500}],
        }


class _FakeBackend(PlatformBackend):
    def __init__(self) -> None:
        super().__init__()
        self._audio = _FakeAudio()
        self._media = _FakeMedia()
        self._macros = _FakeMacros()
        self._telemetry = _FakeTelemetry()
        self._caps = PlatformCapabilities(
            os_name="windows", display_server="win32", audio_mixer=True, media_info=True, macros=True, telemetry=True
        )

    @property
    def capabilities(self) -> PlatformCapabilities:
        return self._caps

    @property
    def audio(self) -> AudioBackend:
        return self._audio

    @property
    def media(self) -> MediaBackend:
        return self._media

    @property
    def macros(self) -> MacroBackend:
        return self._macros

    @property
    def telemetry(self) -> TelemetryBackend:
        return self._telemetry


class RemoteDisplayTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg_dir = Path(self.tmp.name)
        self.backend = _FakeBackend()
        self.service = CompanionService(
            config_dir=self.cfg_dir,
            backend=self.backend,
            http_port=0,
            enable_remote_display=False,
            enable_bluetooth=False,
            enable_cardputer=False,
        )
        self.state = self.service.shared_state
        self.state.set_device_connection(True, "BLE GATT", "M5Cardputer", "0.6.0")
        self.state.update_audio_media(
            master_vol=64,
            master_mute=False,
            apps=[{"id": "firefox.exe", "name": "Firefox", "vol": 80, "mute": False, "pin": True}],
            now_playing={"st": "PLAY", "title": "Time", "artist": "Pink Floyd", "app": "Spotify"},
        )
        self.state.update_macros(self.backend.macros.get_rich_pages())
        self.state.update_telemetry(self.backend.telemetry.poll())

        self.auth = DisplayAuthManager(self.cfg_dir)
        self.server = RemoteDisplayServer(
            self.state,
            bind_host="127.0.0.1",
            http_port=0,
            discovery_port=0,
            action_handler=self.service.execute_http_action,
            artwork_provider=self.backend.media.get_artwork,
            auth_manager=self.auth,
        )
        self.assertTrue(self.server.start())
        self.base_url = f"http://127.0.0.1:{self.server.port}"

    def tearDown(self) -> None:
        self.server.stop()
        self.tmp.cleanup()

    def _post_cmd(self, payload: Dict[str, Any], headers: Optional[Dict[str, str]] = None) -> Tuple[int, Dict[str, Any]]:
        hdrs = {
            "Content-Type": "application/json",
            "X-CardDeck-Requested-With": "CardDeckUI",
            "X-CardDeck-Token": self.auth.token,
        }
        if headers is not None:
            hdrs = headers
        req = Request(
            self.base_url + "/api/cmd",
            data=json.dumps(payload).encode("utf-8"),
            headers=hdrs,
            method="POST",
        )
        try:
            with urlopen(req) as resp:
                return (resp.status, json.loads(resp.read().decode("utf-8")))
        except HTTPError as err:
            raw = err.read().decode("utf-8")
            try:
                return (err.code, json.loads(raw))
            except Exception:
                return (err.code, {"raw": raw})

    def test_lan_ip_filter(self) -> None:
        self.assertTrue(is_local_network_ip("127.0.0.1"))
        self.assertTrue(is_local_network_ip("192.168.0.27"))
        self.assertTrue(is_local_network_ip("10.0.0.5"))
        self.assertTrue(is_local_network_ip("172.16.1.4"))
        self.assertFalse(is_local_network_ip("8.8.8.8"))
        self.assertFalse(is_local_network_ip("1.1.1.1"))

    def test_endpoints_and_no_hermes(self) -> None:
        with urlopen(self.base_url + "/") as resp:
            self.assertEqual(resp.status, 200)
            html = resp.read().decode("utf-8")
            self.assertIn("CARDDECK", html)
            self.assertNotIn("HERMES", html.upper())
            # Token must NEVER be leaked in HTML
            self.assertNotIn(self.auth.token, html)

        with urlopen(self.base_url + "/api/health") as resp:
            health = json.loads(resp.read().decode("utf-8"))
            self.assertTrue(health["ok"])
            self.assertEqual(health["service"], "carddeck-display")

        with urlopen(self.base_url + "/api/state") as resp:
            st = json.loads(resp.read().decode("utf-8"))
            self.assertEqual(st["display"]["view_mode"], "OVERVIEW")
            self.assertNotIn("hermes", st)
            self.assertEqual(st["audio"]["master_vol"], 64)

        with urlopen(self.base_url + "/api/artwork?rev=1") as resp:
            self.assertEqual(resp.status, 200)
            self.assertTrue(resp.read().startswith(b"\x89PNG"))

        # Non-control routes still reject POST with 405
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

        # Disconnect Cardputer -> FOLLOW gracefully returns to OVERVIEW
        self.state.apply_display_command("toggle_view")
        self.state.set_device_connection(False, "OFFLINE")
        self.assertEqual(self.state.get_state_payload()["display"]["view_mode"], "OVERVIEW")

    def test_auth_csrf_and_origin_protection(self) -> None:
        # Missing CSRF header -> 403
        code, _ = self._post_cmd(
            {"action": "master_vol", "delta": 5},
            headers={"Content-Type": "application/json", "X-CardDeck-Token": self.auth.token},
        )
        self.assertEqual(code, 403)

        # Missing auth token & cookie -> 401
        code, _ = self._post_cmd(
            {"action": "master_vol", "delta": 5},
            headers={"Content-Type": "application/json", "X-CardDeck-Requested-With": "CardDeckUI"},
        )
        self.assertEqual(code, 401)

        # Cross-origin attack -> 403
        code, _ = self._post_cmd(
            {"action": "master_vol", "delta": 5},
            headers={
                "Content-Type": "application/json",
                "X-CardDeck-Requested-With": "CardDeckUI",
                "X-CardDeck-Token": self.auth.token,
                "Origin": "http://evil.example",
            },
        )
        self.assertEqual(code, 403)

    def test_direct_os_controls_without_cardputer(self) -> None:
        # Master volume +5%
        code, body = self._post_cmd({"action": "master_vol", "delta": 5})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(self.backend._audio.vol, 55)
        self.assertEqual(body["state"]["audio"]["master_vol"], 55)

        # App volume -5%
        code, body = self._post_cmd({"action": "app_vol", "id": "firefox.exe", "delta": -5})
        self.assertEqual(code, 200)
        self.assertEqual(self.backend._audio.apps[0]["vol"], 75)

        # Direct media play/pause & seek (no Cardputer HID)
        code, _ = self._post_cmd({"action": "media_play_pause"})
        self.assertEqual(code, 200)
        self.assertIn("play_pause", self.backend._media.actions)

        code, body = self._post_cmd({"action": "media_seek", "pos": 95})
        self.assertEqual(code, 200)
        self.assertIn("seek:95", self.backend._media.actions)
        self.assertIn("clock", body["state"])
        self.assertIsInstance(body["state"]["clock"]["utc_offset_min"], int)

        # Accent & theme persistence
        code, body = self._post_cmd({"action": "display_cmd", "cmd": "set_accent", "value": "mint"})
        self.assertEqual(code, 200)
        self.assertEqual(body["state"]["display"]["accent"], "mint")
        reloaded_acc = SharedDisplayState(os_name="windows", config_dir=self.cfg_dir)
        self.assertEqual(reloaded_acc.get_state_payload()["display"]["accent"], "mint")

        # Non-disruptive macro runs directly with allow_hid=False
        code, body = self._post_cmd({"action": "macro_run", "id": "mic_mute"})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(self.backend._macros.ran[-1], ("mic_mute", False))

        # Disruptive macro REQUIRES confirmed=True
        code, body = self._post_cmd({"action": "macro_run", "id": "lock_pc", "confirmed": False})
        self.assertEqual(code, 400)
        self.assertFalse(body["ok"])

        code, body = self._post_cmd({"action": "macro_run", "id": "lock_pc", "confirmed": True})
        self.assertEqual(code, 200)
        self.assertTrue(body["ok"])
        self.assertEqual(self.backend._macros.ran[-1], ("lock_pc", False))

        # Unknown / arbitrary macro rejected
        code, body = self._post_cmd({"action": "macro_run", "id": "rm -rf /", "confirmed": True})
        self.assertEqual(code, 400)
        self.assertFalse(body["ok"])

    def test_theme_persistence_and_cookie_session(self) -> None:
        # Request / with X-CardDeck-Token -> receives HttpOnly session cookie
        req = Request(self.base_url + "/", headers={"X-CardDeck-Token": self.auth.token})
        with urlopen(req) as resp:
            set_cookie = resp.headers.get("Set-Cookie", "")
            self.assertIn("carddeck_sid=", set_cookie)
            self.assertIn("HttpOnly", set_cookie)
            cookie_pair = set_cookie.split(";", 1)[0]

        # Use ONLY the HttpOnly cookie (no token header) to toggle theme to light
        code, body = self._post_cmd(
            {"action": "display_cmd", "cmd": "set_theme", "value": "light"},
            headers={
                "Content-Type": "application/json",
                "X-CardDeck-Requested-With": "CardDeckUI",
                "Cookie": cookie_pair,
            },
        )
        self.assertEqual(code, 200)
        self.assertEqual(body["state"]["display"]["theme"], "light")

        # Verify session cookie survives a fresh DisplayAuthManager (companion restart)
        restarted_auth = DisplayAuthManager(self.cfg_dir)
        sid_val = cookie_pair.split("=", 1)[1]
        self.assertTrue(restarted_auth.verify_session(sid_val))
        self.assertNotEqual(sid_val, restarted_auth.token)  # Raw token never leaked into cookie

        # Verify persistence across fresh SharedDisplayState load
        reloaded = SharedDisplayState(os_name="windows", config_dir=self.cfg_dir)
        self.assertEqual(reloaded.get_state_payload()["display"]["theme"], "light")

    def test_single_instance_lock(self) -> None:
        lock1 = SingleInstanceLock(self.cfg_dir, name="CardDeckUnitTestLock")
        lock2 = SingleInstanceLock(self.cfg_dir, name="CardDeckUnitTestLock")
        self.assertTrue(lock1.acquire())
        self.assertFalse(lock2.acquire())
        lock1.release()
        self.assertTrue(lock2.acquire())
        lock2.release()

    def test_artwork_jpeg_optimization(self) -> None:
        from io import BytesIO
        from PIL import Image
        if sys.platform == "win32":
            from carddeck_companion.backends.windows.media import optimize_artwork_bytes
        else:
            from carddeck_companion.backends.linux.media import optimize_artwork_bytes

        buf = BytesIO()
        Image.new("RGBA", (640, 640), (40, 120, 200, 255)).save(buf, format="PNG")
        raw_png = buf.getvalue()
        opt_bytes, mime = optimize_artwork_bytes(raw_png)
        self.assertEqual(mime, "image/jpeg")
        self.assertTrue(opt_bytes.startswith(b"\xff\xd8\xff"))
        with Image.open(BytesIO(opt_bytes)) as out_img:
            self.assertLessEqual(out_img.size[0], 280)
            self.assertLessEqual(out_img.size[1], 280)


if __name__ == "__main__":
    unittest.main()
