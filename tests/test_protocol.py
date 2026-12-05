"""Unit tests for CardDeck v1 NDJSON protocol."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion"))

from carddeck_companion.protocol import (  # noqa: E402
    build_hello,
    build_macro_ack,
    build_macros_message,
    build_state_message,
    build_sys_message,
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

    def test_macros_and_sys_messages(self) -> None:
        raw_macros = build_macros_message(
            [{"name": "QUICK", "items": [{"id": "mic_mute", "lbl": "MIC MUTE"}]}]
        )
        m_dec = decode_message(raw_macros)
        self.assertIsNotNone(m_dec)
        self.assertEqual(m_dec["t"], "macros")
        self.assertEqual(m_dec["pages"][0]["items"][0]["id"], "mic_mute")

        raw_ack = build_macro_ack("mic_mute", True, "MIC:MUTED")
        ack_dec = decode_message(raw_ack)
        self.assertIsNotNone(ack_dec)
        self.assertEqual(ack_dec["t"], "macro_ack")
        self.assertTrue(ack_dec["ok"])

        raw_sys = build_sys_message(
            {
                "cpu": 15,
                "gpu": 8,
                "ram": 62,
                "ram_u": 19.8,
                "ram_t": 32.0,
                "ctemp": -1,
                "gtemp": 43,
                "rx": 250,
                "tx": 40,
                "disk_f": 120,
                "disk_p": 76,
                "up": 3600,
                "top": [{"n": "firefox", "c": 7, "m": 1200}],
            }
        )
        s_dec = decode_message(raw_sys)
        self.assertIsNotNone(s_dec)
        self.assertEqual(s_dec["t"], "sys")
        self.assertEqual(s_dec["ctemp"], -1)
        self.assertEqual(s_dec["gtemp"], 43)
        self.assertEqual(s_dec["top"][0]["n"], "firefox")


if __name__ == "__main__":
    unittest.main()
