"""Unit tests for multiplatform companion backend detection and contracts."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion"))

from carddeck_companion.backends import create_backend, detect_platform_name  # noqa: E402
from carddeck_companion.backends.base import FavoritesStore  # noqa: E402


class BackendArchitectureTests(unittest.TestCase):
    def test_platform_detection(self) -> None:
        self.assertEqual(detect_platform_name("win32"), "windows")
        self.assertEqual(detect_platform_name("linux"), "linux")
        self.assertEqual(detect_platform_name("linux2"), "linux")

    def test_favorites_store_persists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "mixer_favorites.json"
            store = FavoritesStore(path)
            self.assertFalse(store.is_pinned("firefox.exe"))

            self.assertTrue(store.toggle("Firefox.exe"))
            self.assertTrue(store.is_pinned("firefox.exe"))

            reloaded = FavoritesStore(path)
            self.assertTrue(reloaded.is_pinned("firefox.exe"))
            self.assertFalse(reloaded.toggle("firefox.exe"))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux-only backend check")
    def test_linux_backend_factory(self) -> None:
        repo_cfg = Path(__file__).resolve().parents[1] / "config"
        backend = create_backend(repo_cfg, platform_id="linux")
        try:
            backend.initialize()
            self.assertEqual(backend.capabilities.os_name, "linux")
            self.assertTrue(backend.capabilities.macros)
            self.assertTrue(backend.capabilities.telemetry)

            # Verify authorized macro registry loads pages & rejects unknown IDs
            pages = backend.macros.get_protocol_pages()
            self.assertGreaterEqual(len(pages), 1)
            res = backend.macros.execute("unauthorized_arbitrary_cmd")
            self.assertFalse(res.ok)
            self.assertEqual(res.message, "UNKNOWN")
            # Verify hotkey macro translates to hardware HID chord when allow_hid=True
            sw = backend.macros.execute("switch_win", allow_hid=True)
            self.assertTrue(sw.ok)
            self.assertIsNotNone(sw.hid_chord)

            # Verify real telemetry poll returns valid ranges
            metrics = backend.telemetry.poll()
            self.assertIsNotNone(metrics)
            self.assertGreaterEqual(metrics["cpu"], 0)
            self.assertGreaterEqual(metrics["ram"], 0)
            self.assertGreaterEqual(metrics["disk_p"], 0)
            self.assertIsInstance(metrics["top"], list)

            # Verify audio & media contracts return valid shapes
            vol, mute = backend.audio.get_master_state()
            self.assertGreaterEqual(vol, -1)
            self.assertLessEqual(vol, 100)
            self.assertIsInstance(mute, bool)
            self.assertIsInstance(backend.audio.list_apps(), list)

            media = backend.media.poll()
            self.assertIn(media["st"], ("NONE", "PLAY", "PAUSE", "STOP"))
        finally:
            backend.close()

    @unittest.skipUnless(sys.platform == "win32", "Windows-only backend check")
    def test_windows_backend_factory(self) -> None:
        repo_cfg = Path(__file__).resolve().parents[1] / "config"
        backend = create_backend(repo_cfg, platform_id="win32")
        self.assertEqual(backend.capabilities.os_name, "windows")
        self.assertEqual(backend.capabilities.display_server, "win32")
        self.assertTrue(backend.capabilities.audio_mixer)
        self.assertTrue(backend.capabilities.macros)
        self.assertTrue(backend.capabilities.telemetry)

        # Verify authorized macro registry loads pages & rejects unknown IDs
        pages = backend.macros.get_protocol_pages()
        self.assertGreaterEqual(len(pages), 1)
        res = backend.macros.execute("unauthorized_arbitrary_cmd")
        self.assertFalse(res.ok)
        self.assertEqual(res.message, "UNKNOWN")
        # Verify hotkey macro translates to hardware HID chord
        shot = backend.macros.execute("screenshot")
        self.assertTrue(shot.ok)
        self.assertEqual(shot.hid_chord, (0x0A, 0x16))  # Win+Shift+S

        # Verify real telemetry poll returns valid ranges & honest N/A
        metrics = backend.telemetry.poll()
        self.assertIsNotNone(metrics)
        self.assertGreaterEqual(metrics["cpu"], 0)
        self.assertGreaterEqual(metrics["ram"], 0)
        self.assertGreaterEqual(metrics["disk_p"], 0)
        backend.close()

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux MPRIS artwork resilience tests")
    def test_linux_media_artwork_resilience(self) -> None:
        import base64
        from io import BytesIO
        from PIL import Image
        from carddeck_companion.backends.linux.media import (
            LinuxMediaBackend,
            _fetch_artwork_url,
            _normalize_art_url,
        )

        self.assertEqual(
            _normalize_art_url("https://open.spotify.com/image/ab67616d00001e021234"),
            "https://i.scdn.co/image/ab67616d00001e021234",
        )

        def _make_png(rgb: tuple[int, int, int]) -> bytes:
            buf = BytesIO()
            Image.new("RGBA", (320, 320), (*rgb, 255)).save(buf, format="PNG")
            return buf.getvalue()

        png_a = _make_png((200, 40, 40))
        png_b = _make_png((40, 200, 40))

        # Verify data: URI artwork decoding
        data_uri = "data:image/png;base64," + base64.b64encode(png_a).decode("ascii")
        self.assertEqual(_fetch_artwork_url(data_uri), png_a)

        backend = LinuxMediaBackend()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                ff_dir = Path(tmp) / "firefox-mpris"
                ff_dir.mkdir(parents=True, exist_ok=True)
                art1 = ff_dir / "8138_3.png"
                art1.write_bytes(png_a)

                # 1. Startup mid-song: Firefox omits mpris:artUrl -> disk fallback recovers cover
                rev1 = backend._update_artwork(
                    "Samba Jambo",
                    "Jorge Mautner",
                    "Firefox",
                    "",
                    album="Mil E Uma Noites De Bagda",
                    firefox_pid=8138,
                    is_firefox=True,
                    firefox_dirs=[ff_dir],
                )
                self.assertGreater(rev1, 0)
                img1, mime1, got_rev1 = backend.get_artwork()
                self.assertEqual(got_rev1, rev1)
                self.assertEqual(mime1, "image/jpeg")
                self.assertIsNotNone(img1)

                # 2. Subsequent poll with empty mpris:artUrl on SAME track MUST keep cover intact
                rev1_again = backend._update_artwork(
                    "Samba Jambo",
                    "Jorge Mautner",
                    "Firefox",
                    "",
                    album="Mil E Uma Noites De Bagda",
                    firefox_pid=8138,
                    is_firefox=True,
                    firefox_dirs=[ff_dir],
                )
                self.assertEqual(rev1_again, rev1)
                self.assertEqual(backend.get_artwork()[0], img1)

                # 3. Track changes to DIFFERENT album before Firefox writes the new file:
                #    must NOT attach stale art1 from previous album
                rev2_wait = backend._update_artwork(
                    "Chinelo do Meu Avo",
                    "Moraes Moreira",
                    "Firefox",
                    "",
                    album="Moraes Moreira",
                    firefox_pid=8138,
                    is_firefox=True,
                    firefox_dirs=[ff_dir],
                )
                self.assertEqual(rev2_wait, 0)
                self.assertIsNone(backend.get_artwork()[0])

                # 4. Firefox writes 8138_4.png and briefly emits mpris:artUrl
                art1.unlink()
                art2 = ff_dir / "8138_4.png"
                art2.write_bytes(png_b)
                rev2 = backend._update_artwork(
                    "Chinelo do Meu Avo",
                    "Moraes Moreira",
                    "Firefox",
                    art2.as_uri(),
                    album="Moraes Moreira",
                    firefox_pid=8138,
                    is_firefox=True,
                    firefox_dirs=[ff_dir],
                )
                self.assertGreater(rev2, rev1)
                img2, _mime2, _ = backend.get_artwork()
                self.assertIsNotNone(img2)
                self.assertNotEqual(img2, img1)

                # 5. Firefox drops mpris:artUrl 700ms later -> cover stays rock-solid
                rev2_hold = backend._update_artwork(
                    "Chinelo do Meu Avo",
                    "Moraes Moreira",
                    "Firefox",
                    "",
                    album="Moraes Moreira",
                    firefox_pid=8138,
                    is_firefox=True,
                    firefox_dirs=[ff_dir],
                )
                self.assertEqual(rev2_hold, rev2)
                self.assertEqual(backend.get_artwork()[0], img2)
        finally:
            backend.close()


if __name__ == "__main__":
    unittest.main()
