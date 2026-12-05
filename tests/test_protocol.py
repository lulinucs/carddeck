"""Unit tests for CardDeck v1 NDJSON protocol."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion"))

from carddeck_companion.protocol import (  # noqa: E402
    build_hello,
    build_state_message,
    decode_message,
    to_ascii_label,
)


class ProtocolTests(unittest.TestCase):
    def test_hello_roundtrip(self) -> None:
        raw = build_hello()
        self.assertTrue(raw.endswith(b"\n"))
        decoded = decode_message(raw)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded["v"], 1)
        self.assertEqual(decoded["t"], "hello")

    def test_state_message_sanitizes_and_limits(self) -> None:
        apps = [
            {"id": f"app{i}.exe", "name": f"Música {i} — Test", "vol": i * 5, "mute": False, "pin": i == 0}
            for i in range(15)
        ]
        raw = build_state_message(
            master_vol=72,
            master_mute=False,
            now_playing={"st": "PLAY", "title": "Bohemian Rhapsody — Remastered 2011", "artist": "Queen", "app": "Spotify"},
            apps=apps,
        )
        decoded = decode_message(raw)
        self.assertIsNotNone(decoded)
        self.assertEqual(decoded["m"]["vol"], 72)
        self.assertEqual(len(decoded["apps"]), 10)
        self.assertEqual(decoded["apps"][0]["pin"], True)
        self.assertLessEqual(len(decoded["now"]["title"]), 28)

    def test_invalid_messages_rejected(self) -> None:
        self.assertIsNone(decode_message(b""))
        self.assertIsNone(decode_message(b"not json"))
        self.assertIsNone(decode_message(b'{"v":2,"t":"ping"}'))
        self.assertIsNone(decode_message(b'{"v":1}'))
        self.assertIsNone(decode_message(b"{" + b"a" * 2200 + b"}"))

    def test_ascii_normalization(self) -> None:
        self.assertEqual(to_ascii_label("Café  com\tAçaí", 20), "Cafe com Acai")


if __name__ == "__main__":
    unittest.main()
