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


def build_macros_message(pages: list[Dict[str, Any]]) -> bytes:
    clean_pages = []
    for p in pages[:4]:
        items = [
            {
                "id": to_ascii_label(str(it.get("id", "")), 20),
                "lbl": to_ascii_label(str(it.get("lbl", "")), 10),
            }
            for it in p.get("items", [])[:6]
            if it.get("id")
        ]
        clean_pages.append({"name": to_ascii_label(str(p.get("name", "PAGE")), 10), "items": items})
    return encode_message("macros", pages=clean_pages)


def build_macro_ack(macro_id: str, ok: bool, msg: str) -> bytes:
    return encode_message(
        "macro_ack",
        id=to_ascii_label(macro_id, 20),
        ok=bool(ok),
        msg=to_ascii_label(msg, 18),
    )


def build_hid_key(modifiers: int, key: int) -> bytes:
    return encode_message("hid_key", mod=int(modifiers) & 0xFF, key=int(key) & 0xFF)


def build_disp_ack(
    view_mode: str,
    blackout: bool,
    show_details: bool,
    theme: str = "dark",
) -> bytes:
    return encode_message(
        "disp_ack",
        mode=to_ascii_label(view_mode, 10),
        blk=bool(blackout),
        info=bool(show_details),
        theme=to_ascii_label(theme, 8),
    )


# Standard USB HID Usage Table 1.12 (Keyboard/Keypad Page 0x07)
_HID_MODIFIERS = {
    "ctrl": 0x01,
    "lctrl": 0x01,
    "shift": 0x02,
    "lshift": 0x02,
    "alt": 0x04,
    "lalt": 0x04,
    "win": 0x08,
    "lwin": 0x08,
    "super": 0x08,
    "gui": 0x08,
    "rctrl": 0x10,
    "rshift": 0x20,
    "ralt": 0x40,
    "rwin": 0x80,
}

_HID_KEYS = {
    "enter": 0x28,
    "return": 0x28,
    "esc": 0x29,
    "escape": 0x29,
    "backspace": 0x2A,
    "tab": 0x2B,
    "space": 0x2C,
    "printscreen": 0x46,
    "insert": 0x49,
    "home": 0x4A,
    "pgup": 0x4B,
    "delete": 0x4C,
    "del": 0x4C,
    "end": 0x4D,
    "pgdn": 0x4E,
    "right": 0x4F,
    "left": 0x50,
    "down": 0x51,
    "up": 0x52,
}
for _idx, _ch in enumerate("abcdefghijklmnopqrstuvwxyz"):
    _HID_KEYS[_ch] = 0x04 + _idx
for _idx, _ch in enumerate("1234567890"):
    _HID_KEYS[_ch] = 0x1E + _idx
for _i in range(1, 13):
    _HID_KEYS[f"f{_i}"] = 0x39 + _i


def keys_to_hid_chord(keys: list[str]) -> Optional[tuple[int, int]]:
    """Translate human key names (e.g. ['win', 'shift', 's']) to (hid_mod_mask, hid_keycode)."""
    mod_mask = 0
    key_code = 0
    for raw in keys:
        tok = str(raw).strip().lower()
        if tok in _HID_MODIFIERS:
            mod_mask |= _HID_MODIFIERS[tok]
        elif tok in _HID_KEYS:
            key_code = _HID_KEYS[tok]
        else:
            return None
    if key_code == 0:
        return None
    return (mod_mask, key_code)


def build_sys_message(metrics: Dict[str, Any]) -> bytes:
    top_list = []
    for proc in metrics.get("top", [])[:4]:
        top_list.append(
            {
                "n": to_ascii_label(str(proc.get("n", "")), 12),
                "c": int(proc.get("c", 0)),
                "m": int(proc.get("m", 0)),
            }
        )
    return encode_message(
        "sys",
        cpu=int(metrics.get("cpu", -1)),
        gpu=int(metrics.get("gpu", -1)),
        ram=int(metrics.get("ram", -1)),
        ram_u=float(metrics.get("ram_u", 0.0)),
        ram_t=float(metrics.get("ram_t", 0.0)),
        ctemp=int(metrics.get("ctemp", -1)),
        gtemp=int(metrics.get("gtemp", -1)),
        rx=int(metrics.get("rx", -1)),
        tx=int(metrics.get("tx", -1)),
        disk_f=int(metrics.get("disk_f", -1)),
        disk_p=int(metrics.get("disk_p", -1)),
        up=int(metrics.get("up", -1)),
        top=top_list,
    )
