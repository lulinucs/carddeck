"""Versioned NDJSON protocol helpers for CardDeck <-> Companion (v1)."""

from __future__ import annotations

import json
import unicodedata
from typing import Any, Dict, Optional

from . import PROTOCOL_VERSION, __version__

MAX_LINE_BYTES = 2048
MAX_MIXER_APPS = 10


def to_ascii_label(text: str, max_len: int) -> str:
    """Normalize text to clean printable ASCII suitable for the 5x7 retro LCD font."""
    if not text:
        return ""
    normalized = unicodedata.normalize("NFKD", text)
    ascii_chars = [" " if ch.isspace() else ch for ch in normalized if ch.isspace() or (32 <= ord(ch) <= 126)]
    cleaned = " ".join("".join(ascii_chars).split())
    if len(cleaned) > max_len:
        return cleaned[: max(0, max_len - 2)].rstrip() + ".."
    return cleaned


def encode_message(msg_type: str, **payload: Any) -> bytes:
    """Serialize a v1 protocol message as a single compact UTF-8 NDJSON line."""
    body: Dict[str, Any] = {"v": PROTOCOL_VERSION, "t": msg_type}
    body.update(payload)
    raw = json.dumps(body, separators=(",", ":"), ensure_ascii=True)
    return (raw + "\n").encode("ascii")


def decode_message(line: bytes) -> Optional[Dict[str, Any]]:
    """Parse and validate an incoming NDJSON line; return None on invalid input."""
    if not line or len(line) > MAX_LINE_BYTES:
        return None
    try:
        text = line.decode("utf-8", errors="strict").strip()
        if not text or not text.startswith("{"):
            return None
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(data, dict):
        return None
    if data.get("v") != PROTOCOL_VERSION:
        return None
    if not isinstance(data.get("t"), str):
        return None
    return data


def build_hello() -> bytes:
    return encode_message("hello", app="carddeck-companion", ver=__version__)


def build_ping() -> bytes:
    return encode_message("ping")


def build_state_message(
    master_vol: int,
    master_mute: bool,
    now_playing: Dict[str, str],
    apps: list[Dict[str, Any]],
) -> bytes:
    return encode_message(
        "state",
        m={"vol": int(master_vol), "mute": bool(master_mute)},
        now={
            "st": now_playing.get("st", "NONE"),
            "title": to_ascii_label(now_playing.get("title", ""), 28),
            "artist": to_ascii_label(now_playing.get("artist", ""), 24),
            "app": to_ascii_label(now_playing.get("app", ""), 14),
        },
        apps=[
            {
                "id": a["id"],
                "name": to_ascii_label(a["name"], 12),
                "vol": int(a["vol"]),
                "mute": bool(a["mute"]),
                "pin": bool(a["pin"]),
            }
            for a in apps[:MAX_MIXER_APPS]
        ],
    )
