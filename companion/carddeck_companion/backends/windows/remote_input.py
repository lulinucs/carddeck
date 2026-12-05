"""Windows native SendInput backend for CardDeck Pocket Remote (touchpad + Unicode keyboard).

Design & safety guarantees:
- Pure ctypes Win32 user32.SendInput (zero third-party dependencies, no admin privileges required).
- Every synthesized mouse/keyboard event is tagged with dwExtraInfo = CARDDECK_POCKET_EXTRA_INFO
  so WindowsMouseCaptureBackend (Mouse Bridge) can reliably distinguish and ignore synthetic
  input (zero feedback loops or accidental Genesis cursor handoffs).
- Tracks every held synthetic mouse button and keyboard modifier and guarantees release_all()
  on disconnect, timeout, backgrounding, or process exit (atexit).
- Full Unicode text injection via KEYEVENTF_UNICODE (properly handles Portuguese accents and
  UTF-16 surrogate pairs) without ever logging typed content.
"""

from __future__ import annotations

import atexit
import ctypes
from ctypes import wintypes
import logging
import threading
from typing import Dict, Optional, Set, Tuple

from ..base import RemoteInputBackend

logger = logging.getLogger("carddeck.windows.remote_input")

CARDDECK_POCKET_EXTRA_INFO = 0x4344504B  # 'CDPK'

_INPUT_MOUSE = 0
_INPUT_KEYBOARD = 1

_MOUSEEVENTF_MOVE = 0x0001
_MOUSEEVENTF_LEFTDOWN = 0x0002
_MOUSEEVENTF_LEFTUP = 0x0004
_MOUSEEVENTF_RIGHTDOWN = 0x0008
_MOUSEEVENTF_RIGHTUP = 0x0010
_MOUSEEVENTF_MIDDLEDOWN = 0x0020
_MOUSEEVENTF_MIDDLEUP = 0x0040
_MOUSEEVENTF_WHEEL = 0x0800
_MOUSEEVENTF_HWHEEL = 0x1000

_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_KEYEVENTF_UNICODE = 0x0004

# Strict whitelist of allowed special key names -> (vk_code, is_extended)
ALLOWED_SPECIAL_KEYS: Dict[str, Tuple[int, bool]] = {
    "enter": (0x0D, False),
    "escape": (0x1B, False),
    "esc": (0x1B, False),
    "tab": (0x09, False),
    "backspace": (0x08, False),
    "delete": (0x2E, True),
    "space": (0x20, False),
    "up": (0x26, True),
    "down": (0x28, True),
    "left": (0x25, True),
    "right": (0x27, True),
    "home": (0x24, True),
    "end": (0x23, True),
    "pageup": (0x21, True),
    "pagedown": (0x22, True),
    "ctrl": (0xA2, False),      # VK_LCONTROL
    "alt": (0xA4, False),       # VK_LMENU
    "shift": (0xA0, False),     # VK_LSHIFT
    "win": (0x5B, True),        # VK_LWIN
    "f1": (0x70, False),
    "f2": (0x71, False),
    "f3": (0x72, False),
    "f4": (0x73, False),
    "f5": (0x74, False),
    "f6": (0x75, False),
    "f7": (0x76, False),
    "f8": (0x77, False),
    "f9": (0x78, False),
    "f10": (0x79, False),
    "f11": (0x7A, False),
    "f12": (0x7B, False),
}

_ULONG_PTR = ctypes.c_size_t


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUT_UNION),
    ]


class WindowsRemoteInputBackend(RemoteInputBackend):
    """Injects validated relative mouse & Unicode keyboard events on Windows via SendInput."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
        self._user32.SendInput.restype = wintypes.UINT

        self._held_buttons: Set[str] = set()
        self._held_keys: Set[str] = set()
        atexit.register(self.release_all)

    @property
    def available(self) -> bool:
        return True

    def _send_inputs(self, items: list[_INPUT]) -> bool:
        if not items:
            return True
        arr = (_INPUT * len(items))(*items)
        sent = self._user32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))
        return int(sent) == len(items)

    def _make_mouse_input(self, dx: int, dy: int, flags: int, mouse_data: int = 0) -> _INPUT:
        inp = _INPUT()
        inp.type = _INPUT_MOUSE
        inp.mi.dx = int(dx)
        inp.mi.dy = int(dy)
        inp.mi.mouseData = ctypes.c_uint32(int(mouse_data)).value
        inp.mi.dwFlags = int(flags)
        inp.mi.time = 0
        inp.mi.dwExtraInfo = CARDDECK_POCKET_EXTRA_INFO
        return inp

    def _make_vk_input(self, vk: int, extended: bool, key_up: bool) -> _INPUT:
        flags = (_KEYEVENTF_EXTENDEDKEY if extended else 0) | (_KEYEVENTF_KEYUP if key_up else 0)
        inp = _INPUT()
        inp.type = _INPUT_KEYBOARD
        inp.ki.wVk = int(vk)
        inp.ki.wScan = 0
        inp.ki.dwFlags = flags
        inp.ki.time = 0
        inp.ki.dwExtraInfo = CARDDECK_POCKET_EXTRA_INFO
        return inp

    def _make_unicode_input(self, code_unit: int, key_up: bool) -> _INPUT:
        flags = _KEYEVENTF_UNICODE | (_KEYEVENTF_KEYUP if key_up else 0)
        inp = _INPUT()
        inp.type = _INPUT_KEYBOARD
        inp.ki.wVk = 0
        inp.ki.wScan = int(code_unit)
        inp.ki.dwFlags = flags
        inp.ki.time = 0
        inp.ki.dwExtraInfo = CARDDECK_POCKET_EXTRA_INFO
        return inp

    def move_relative(self, dx: int, dy: int) -> bool:
        cdx = max(-240, min(240, int(dx)))
        cdy = max(-240, min(240, int(dy)))
        if cdx == 0 and cdy == 0:
            return True
        with self._lock:
            return self._send_inputs([self._make_mouse_input(cdx, cdy, _MOUSEEVENTF_MOVE)])

    def mouse_button(self, button: str, down: bool) -> bool:
        b = button.strip().lower()
        flag_map = {
            "left": (_MOUSEEVENTF_LEFTDOWN, _MOUSEEVENTF_LEFTUP),
            "right": (_MOUSEEVENTF_RIGHTDOWN, _MOUSEEVENTF_RIGHTUP),
            "middle": (_MOUSEEVENTF_MIDDLEDOWN, _MOUSEEVENTF_MIDDLEUP),
        }
        pair = flag_map.get(b)
        if pair is None:
            return False
        flag = pair[0] if down else pair[1]
        with self._lock:
            ok = self._send_inputs([self._make_mouse_input(0, 0, flag)])
            if down:
                self._held_buttons.add(b)
            else:
                self._held_buttons.discard(b)
            return ok

    def scroll(self, dx: int, dy: int) -> bool:
        items: list[_INPUT] = []
        cdy = max(-1200, min(1200, int(dy)))
        cdx = max(-1200, min(1200, int(dx)))
        if cdy != 0:
            items.append(self._make_mouse_input(0, 0, _MOUSEEVENTF_WHEEL, cdy))
        if cdx != 0:
            items.append(self._make_mouse_input(0, 0, _MOUSEEVENTF_HWHEEL, cdx))
        if not items:
            return True
        with self._lock:
            return self._send_inputs(items)

    def send_text(self, text: str) -> bool:
        if not text:
            return True
        # Encode to UTF-16LE code units so accented chars & non-BMP Unicode work reliably
        raw_u16 = text.encode("utf-16-le", errors="ignore")
        code_units = [
            int.from_bytes(raw_u16[i : i + 2], "little")
            for i in range(0, len(raw_u16), 2)
        ]
        if not code_units:
            return True

        items: list[_INPUT] = []
        for cu in code_units:
            if cu == 0x000A:  # newline -> Enter
                items.append(self._make_vk_input(0x0D, False, False))
                items.append(self._make_vk_input(0x0D, False, True))
            elif cu == 0x0009:  # tab
                items.append(self._make_vk_input(0x09, False, False))
                items.append(self._make_vk_input(0x09, False, True))
            else:
                items.append(self._make_unicode_input(cu, False))
                items.append(self._make_unicode_input(cu, True))

        with self._lock:
            return self._send_inputs(items)

    def send_key(self, key_name: str, down: Optional[bool] = None) -> bool:
        k = key_name.strip().lower()
        spec = ALLOWED_SPECIAL_KEYS.get(k)
        if spec is None:
            return False
        vk, extended = spec
        with self._lock:
            if down is None:
                return self._send_inputs([
                    self._make_vk_input(vk, extended, False),
                    self._make_vk_input(vk, extended, True),
                ])
            ok = self._send_inputs([self._make_vk_input(vk, extended, not down)])
            if down:
                self._held_keys.add(k)
            else:
                self._held_keys.discard(k)
            return ok

    def release_all(self) -> None:
        with self._lock:
            items: list[_INPUT] = []
            btn_up = {
                "left": _MOUSEEVENTF_LEFTUP,
                "right": _MOUSEEVENTF_RIGHTUP,
                "middle": _MOUSEEVENTF_MIDDLEUP,
            }
            for b in list(self._held_buttons):
                if b in btn_up:
                    items.append(self._make_mouse_input(0, 0, btn_up[b]))
            self._held_buttons.clear()

            for k in list(self._held_keys):
                spec = ALLOWED_SPECIAL_KEYS.get(k)
                if spec is not None:
                    items.append(self._make_vk_input(spec[0], spec[1], True))
            self._held_keys.clear()

            if items:
                try:
                    self._send_inputs(items)
                except Exception:
                    pass
