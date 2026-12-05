"""Linux X11 XTest native remote input backend for CardDeck Pocket Remote & Macros.

Design & safety guarantees:
- Pure ctypes against `libX11.so.6` + `libXtst.so.6` (zero external binaries, no root needed).
- Relative mouse movement, left/right/middle buttons, smooth accumulated vertical & horizontal
  scroll (X11 buttons 4/5/6/7), whitelisted special keys, and full Unicode text input
  (including PT-BR accents via X11 keysyms + temporary unused-keycode binding when needed).
- Tracks every held synthetic button and key, and guarantees `release_all()` on disconnect,
  timeout, revocation, or process exit (`atexit`).
- On Wayland sessions without X11 display, honestly reports `available = False`.
"""

from __future__ import annotations

import atexit
import ctypes
import logging
import os
import threading
import time
from typing import Dict, List, Optional, Set, Tuple

from ..base import RemoteInputBackend

logger = logging.getLogger("carddeck.linux.remote_input")

# Strict whitelist of allowed special key names -> X11 KeySym name
ALLOWED_SPECIAL_KEYSYMS: Dict[str, str] = {
    "enter": "Return",
    "return": "Return",
    "escape": "Escape",
    "esc": "Escape",
    "tab": "Tab",
    "backspace": "BackSpace",
    "delete": "Delete",
    "del": "Delete",
    "space": "space",
    "up": "Up",
    "down": "Down",
    "left": "Left",
    "right": "Right",
    "home": "Home",
    "end": "End",
    "pageup": "Prior",
    "pgup": "Prior",
    "pagedown": "Next",
    "pgdn": "Next",
    "prtsc": "Print",
    "printscreen": "Print",
    "ctrl": "Control_L",
    "control": "Control_L",
    "lctrl": "Control_L",
    "alt": "Alt_L",
    "lalt": "Alt_L",
    "shift": "Shift_L",
    "lshift": "Shift_L",
    "win": "Super_L",
    "lwin": "Super_L",
    "super": "Super_L",
    "meta": "Super_L",
    "f1": "F1",
    "f2": "F2",
    "f3": "F3",
    "f4": "F4",
    "f5": "F5",
    "f6": "F6",
    "f7": "F7",
    "f8": "F8",
    "f9": "F9",
    "f10": "F10",
    "f11": "F11",
    "f12": "F12",
}

_BUTTON_MAP: Dict[str, int] = {
    "left": 1,
    "middle": 2,
    "right": 3,
}

# Accumulate wheel deltas (Windows sends 120 per notch; touchpad sends smaller increments)
_SCROLL_STEP_UNITS = 60


class LinuxRemoteInputBackend(RemoteInputBackend):
    """Injects validated mouse & Unicode keyboard events on Linux X11 via XTest."""

    def __init__(self, display_name: Optional[str] = None) -> None:
        self._lock = threading.Lock()
        self._display_name = display_name if display_name is not None else os.environ.get("DISPLAY", "")
        self._x11: Any = None
        self._xtst: Any = None
        self._dpy: Optional[int] = None
        self._available = False
        self._shift_keycode: int = 0
        self._min_keycode: int = 8
        self._max_keycode: int = 255
        self._scratch_keycode: int = 0

        self._held_buttons: Set[str] = set()
        self._held_keys: Set[str] = set()
        self._scroll_rem_x: int = 0
        self._scroll_rem_y: int = 0

        self._init_x11()
        atexit.register(self.close)

    def _init_x11(self) -> None:
        session_type = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
        if session_type == "wayland" and not self._display_name:
            logger.info("Pocket Remote XTest inactive on pure Wayland session.")
            return
        if not self._display_name:
            logger.info("Pocket Remote XTest inactive (DISPLAY not set).")
            return
        try:
            x11 = ctypes.CDLL("libX11.so.6")
            xtst = ctypes.CDLL("libXtst.so.6")
        except OSError as exc:
            logger.info("Pocket Remote X11/XTest libraries unavailable: %s", exc)
            return

        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.restype = ctypes.c_int
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XFlush.restype = ctypes.c_int
        x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XSync.restype = ctypes.c_int
        x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x11.XStringToKeysym.restype = ctypes.c_ulong
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        x11.XDisplayKeycodes.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
        ]
        x11.XDisplayKeycodes.restype = ctypes.c_int
        x11.XGetKeyboardMapping.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ubyte,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_int),
        ]
        x11.XGetKeyboardMapping.restype = ctypes.POINTER(ctypes.c_ulong)
        x11.XChangeKeyboardMapping.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.c_int,
        ]
        x11.XChangeKeyboardMapping.restype = ctypes.c_int
        x11.XFree.argtypes = [ctypes.c_void_p]
        x11.XFree.restype = ctypes.c_int

        xtst.XTestQueryExtension.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
        ]
        xtst.XTestQueryExtension.restype = ctypes.c_int
        xtst.XTestFakeRelativeMotionEvent.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeRelativeMotionEvent.restype = ctypes.c_int
        xtst.XTestFakeButtonEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeButtonEvent.restype = ctypes.c_int
        xtst.XTestFakeKeyEvent.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_int, ctypes.c_ulong]
        xtst.XTestFakeKeyEvent.restype = ctypes.c_int

        dpy = x11.XOpenDisplay(self._display_name.encode("utf-8"))
        if not dpy:
            logger.info("Pocket Remote could not open X11 display %r.", self._display_name)
            return

        ev, err, maj, mn = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        if not xtst.XTestQueryExtension(dpy, ctypes.byref(ev), ctypes.byref(err), ctypes.byref(maj), ctypes.byref(mn)):
            x11.XCloseDisplay(dpy)
            logger.info("XTest extension not available on display %r.", self._display_name)
            return

        self._x11 = x11
        self._xtst = xtst
        self._dpy = dpy
        self._shift_keycode = int(x11.XKeysymToKeycode(dpy, x11.XStringToKeysym(b"Shift_L")))

        min_kc, max_kc = ctypes.c_int(8), ctypes.c_int(255)
        x11.XDisplayKeycodes(dpy, ctypes.byref(min_kc), ctypes.byref(max_kc))
        self._min_keycode = max(8, min_kc.value)
        self._max_keycode = min(255, max_kc.value)
        self._scratch_keycode = self._find_unused_keycode()
        self._available = True
        logger.info("Linux Pocket Remote input ready via X11 XTest (DISPLAY=%s).", self._display_name)

    def _find_unused_keycode(self) -> int:
        if not self._dpy:
            return 0
        count = self._max_keycode - self._min_keycode + 1
        syms_per_kc = ctypes.c_int(0)
        mapping = self._x11.XGetKeyboardMapping(
            self._dpy, self._min_keycode, count, ctypes.byref(syms_per_kc)
        )
        if not mapping:
            return 0
        try:
            stride = max(1, syms_per_kc.value)
            # Search from high keycodes downward for an empty slot
            for kc in range(self._max_keycode, self._min_keycode - 1, -1):
                base = (kc - self._min_keycode) * stride
                if all(mapping[base + j] == 0 for j in range(stride)):
                    return kc
        finally:
            self._x11.XFree(mapping)
        return 0

    @property
    def available(self) -> bool:
        return self._available

    def close(self) -> None:
        self.release_all()
        with self._lock:
            if self._dpy and self._x11:
                try:
                    self._x11.XCloseDisplay(self._dpy)
                except Exception:
                    pass
                self._dpy = None
            self._available = False

    def _keysym_for_name(self, name: str) -> int:
        if not self._x11:
            return 0
        ks_name = ALLOWED_SPECIAL_KEYSYMS.get(name)
        if ks_name is not None:
            return int(self._x11.XStringToKeysym(ks_name.encode("ascii")))
        if len(name) == 1:
            ch = name
            if "a" <= ch <= "z" or "0" <= ch <= "9":
                return int(self._x11.XStringToKeysym(ch.encode("ascii")))
        return 0

    def _lookup_keycode_and_shift(self, keysym: int) -> Tuple[int, bool]:
        """Find (keycode, needs_shift) for a keysym in the active X11 keymap."""
        if not self._dpy or not keysym:
            return (0, False)
        kc = int(self._x11.XKeysymToKeycode(self._dpy, keysym))
        if kc == 0:
            return (0, False)
        syms_per_kc = ctypes.c_int(0)
        mapping = self._x11.XGetKeyboardMapping(self._dpy, kc, 1, ctypes.byref(syms_per_kc))
        if not mapping:
            return (kc, False)
        try:
            stride = max(1, syms_per_kc.value)
            if mapping[0] == keysym:
                return (kc, False)
            if stride >= 2 and mapping[1] == keysym:
                return (kc, True)
            return (kc, False)
        finally:
            self._x11.XFree(mapping)

    def move_relative(self, dx: int, dy: int) -> bool:
        if not self._available or not self._dpy:
            return False
        cdx = max(-240, min(240, int(dx)))
        cdy = max(-240, min(240, int(dy)))
        if cdx == 0 and cdy == 0:
            return True
        with self._lock:
            if not self._dpy:
                return False
            self._xtst.XTestFakeRelativeMotionEvent(self._dpy, cdx, cdy, 0)
            self._x11.XFlush(self._dpy)
            return True

    def mouse_button(self, button: str, down: bool) -> bool:
        if not self._available or not self._dpy:
            return False
        b = button.strip().lower()
        btn_num = _BUTTON_MAP.get(b)
        if btn_num is None:
            return False
        with self._lock:
            if not self._dpy:
                return False
            self._xtst.XTestFakeButtonEvent(self._dpy, btn_num, 1 if down else 0, 0)
            self._x11.XFlush(self._dpy)
            if down:
                self._held_buttons.add(b)
            else:
                self._held_buttons.discard(b)
            return True

    def scroll(self, dx: int, dy: int) -> bool:
        if not self._available or not self._dpy:
            return False
        cdx = max(-1200, min(1200, int(dx)))
        cdy = max(-1200, min(1200, int(dy)))
        with self._lock:
            if not self._dpy:
                return False
            self._scroll_rem_y += cdy
            self._scroll_rem_x += cdx

            clicks_y = int(self._scroll_rem_y / _SCROLL_STEP_UNITS)
            if clicks_y != 0:
                self._scroll_rem_y -= clicks_y * _SCROLL_STEP_UNITS
                btn = 4 if clicks_y > 0 else 5
                for _ in range(min(12, abs(clicks_y))):
                    self._xtst.XTestFakeButtonEvent(self._dpy, btn, 1, 0)
                    self._xtst.XTestFakeButtonEvent(self._dpy, btn, 0, 0)

            clicks_x = int(self._scroll_rem_x / _SCROLL_STEP_UNITS)
            if clicks_x != 0:
                self._scroll_rem_x -= clicks_x * _SCROLL_STEP_UNITS
                btn = 7 if clicks_x > 0 else 6
                for _ in range(min(12, abs(clicks_x))):
                    self._xtst.XTestFakeButtonEvent(self._dpy, btn, 1, 0)
                    self._xtst.XTestFakeButtonEvent(self._dpy, btn, 0, 0)

            self._x11.XFlush(self._dpy)
            return True

    def _type_char_locked(self, ch: str) -> None:
        assert self._dpy is not None
        cp = ord(ch)
        if ch == "\n":
            ks = int(self._x11.XStringToKeysym(b"Return"))
        elif ch == "\t":
            ks = int(self._x11.XStringToKeysym(b"Tab"))
        elif 0x20 <= cp <= 0x7E:
            ks = cp  # X11 Latin-1 keysyms equal Unicode codepoints for 0x20..0x7E
        else:
            ks = int(self._x11.XStringToKeysym(f"U{cp:04X}".encode("ascii")))

        if not ks:
            return

        kc, needs_shift = self._lookup_keycode_and_shift(ks)
        if kc != 0:
            if needs_shift and self._shift_keycode:
                self._xtst.XTestFakeKeyEvent(self._dpy, self._shift_keycode, 1, 0)
            self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1, 0)
            self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
            if needs_shift and self._shift_keycode:
                self._xtst.XTestFakeKeyEvent(self._dpy, self._shift_keycode, 0, 0)
            return

        # Character not directly mapped in current keyboard layout (e.g. accented Unicode):
        # temporarily map it onto an unused scratch keycode, press/release, then clear.
        if self._scratch_keycode:
            sym_arr = (ctypes.c_ulong * 2)(ks, ks)
            self._x11.XChangeKeyboardMapping(self._dpy, self._scratch_keycode, 2, sym_arr, 1)
            self._x11.XSync(self._dpy, 0)
            self._xtst.XTestFakeKeyEvent(self._dpy, self._scratch_keycode, 1, 0)
            self._xtst.XTestFakeKeyEvent(self._dpy, self._scratch_keycode, 0, 0)
            self._x11.XSync(self._dpy, 0)
            empty_arr = (ctypes.c_ulong * 2)(0, 0)
            self._x11.XChangeKeyboardMapping(self._dpy, self._scratch_keycode, 2, empty_arr, 1)

    def send_text(self, text: str) -> bool:
        if not self._available or not self._dpy:
            return False
        if not text:
            return True
        with self._lock:
            if not self._dpy:
                return False
            for ch in text:
                self._type_char_locked(ch)
            self._x11.XFlush(self._dpy)
            return True

    def send_key(self, key_name: str, down: Optional[bool] = None) -> bool:
        if not self._available or not self._dpy:
            return False
        k = key_name.strip().lower()
        if k not in ALLOWED_SPECIAL_KEYSYMS:
            return False
        ks = self._keysym_for_name(k)
        if not ks:
            return False
        with self._lock:
            if not self._dpy:
                return False
            kc = int(self._x11.XKeysymToKeycode(self._dpy, ks))
            if kc == 0:
                return False
            if down is None:
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1, 0)
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
            else:
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1 if down else 0, 0)
                if down:
                    self._held_keys.add(k)
                else:
                    self._held_keys.discard(k)
            self._x11.XFlush(self._dpy)
            return True

    def send_chord(self, keys: List[str]) -> bool:
        """Send a multi-key shortcut chord (used by LinuxMacroBackend)."""
        if not self._available or not self._dpy or not keys:
            return False
        with self._lock:
            if not self._dpy:
                return False
            keycodes: List[int] = []
            for raw in keys:
                ks = self._keysym_for_name(str(raw).strip().lower())
                if not ks:
                    return False
                kc = int(self._x11.XKeysymToKeycode(self._dpy, ks))
                if kc == 0:
                    return False
                keycodes.append(kc)
            for kc in keycodes:
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 1, 0)
                self._x11.XFlush(self._dpy)
                time.sleep(0.012)
            time.sleep(0.025)
            for kc in reversed(keycodes):
                self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
                self._x11.XFlush(self._dpy)
                time.sleep(0.012)
            return True

    def release_all(self) -> None:
        with self._lock:
            if not self._dpy or not self._xtst or not self._x11:
                self._held_buttons.clear()
                self._held_keys.clear()
                return
            for b in list(self._held_buttons):
                btn_num = _BUTTON_MAP.get(b)
                if btn_num is not None:
                    try:
                        self._xtst.XTestFakeButtonEvent(self._dpy, btn_num, 0, 0)
                    except Exception:
                        pass
            self._held_buttons.clear()

            for k in list(self._held_keys):
                ks = self._keysym_for_name(k)
                if ks:
                    kc = int(self._x11.XKeysymToKeycode(self._dpy, ks))
                    if kc:
                        try:
                            self._xtst.XTestFakeKeyEvent(self._dpy, kc, 0, 0)
                        except Exception:
                            pass
            self._held_keys.clear()
            self._scroll_rem_x = 0
            self._scroll_rem_y = 0
            try:
                self._x11.XFlush(self._dpy)
            except Exception:
                pass
