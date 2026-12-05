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


if __name__ == "__main__":
    unittest.main()
