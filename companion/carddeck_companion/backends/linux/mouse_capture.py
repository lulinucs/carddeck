"""Linux X11 Mouse Bridge capture & global hotkey backend (Pop!_OS 24.04 / X11).

Design & safety guarantees:
- Pure ctypes against `libX11.so.6` with a dedicated event-pump thread and `os.pipe()`
  wake-up fd (zero busy-wait CPU overhead when idle).
- Registers toggle (`Ctrl+Alt+G`) and emergency release (`Ctrl+Alt+Escape`) global hotkeys
  with `XGrabKey` across NumLock/CapsLock masks so hotkeys always work reliably.
- Does NOT grab the pointer until capture is explicitly enabled; while captured, installs
  an invisible cursor, warps to screen center anchor, emits relative `(dx, dy)` deltas and
  left-click DOWN/UP events, and swallows pointer input so zero stray clicks hit the PC.
- Guarantees `XUngrabPointer` + cursor position restoration on release, emergency hotkey,
  stop, or process exit (`atexit`).
- On Wayland sessions without X11 display, honestly reports `available = False`.
"""

from __future__ import annotations

import atexit
import ctypes
import logging
import os
import select
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from ..base import MouseCaptureBackend

logger = logging.getLogger("carddeck.linux.mouse")

_KEY_PRESS = 2
_BUTTON_PRESS = 4
_BUTTON_RELEASE = 5
_MOTION_NOTIFY = 6

_SHIFT_MASK = 1 << 0
_LOCK_MASK = 1 << 1      # CapsLock
_CONTROL_MASK = 1 << 2
_MOD1_MASK = 1 << 3      # Alt
_MOD2_MASK = 1 << 4      # NumLock
_MOD4_MASK = 1 << 6      # Super

_BUTTON_PRESS_MASK = 1 << 2
_BUTTON_RELEASE_MASK = 1 << 3
_POINTER_MOTION_MASK = 1 << 6

_GRAB_MODE_ASYNC = 1
_CURRENT_TIME = 0
_GRAB_SUCCESS = 0

_IGNORED_LOCK_MASKS = (0, _MOD2_MASK, _LOCK_MASK, _MOD2_MASK | _LOCK_MASK)

_KEYSYM_MAP: Dict[str, str] = {
    "esc": "Escape",
    "escape": "Escape",
    "pause": "Pause",
    "space": "space",
    "tab": "Tab",
    "enter": "Return",
    "backspace": "BackSpace",
    "home": "Home",
    "end": "End",
    "insert": "Insert",
    "delete": "Delete",
}
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _KEYSYM_MAP[_ch] = _ch
for _d in "0123456789":
    _KEYSYM_MAP[_d] = _d
for _i in range(1, 13):
    _KEYSYM_MAP[f"f{_i}"] = f"F{_i}"


class _XKeyEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("keycode", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class _XButtonEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("button", ctypes.c_uint),
        ("same_screen", ctypes.c_int),
    ]


class _XMotionEvent(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_int),
        ("serial", ctypes.c_ulong),
        ("send_event", ctypes.c_int),
        ("display", ctypes.c_void_p),
        ("window", ctypes.c_ulong),
        ("root", ctypes.c_ulong),
        ("subwindow", ctypes.c_ulong),
        ("time", ctypes.c_ulong),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("x_root", ctypes.c_int),
        ("y_root", ctypes.c_int),
        ("state", ctypes.c_uint),
        ("is_hint", ctypes.c_char),
        ("same_screen", ctypes.c_int),
    ]


class _XEvent(ctypes.Union):
    _fields_ = [
        ("type", ctypes.c_int),
        ("xkey", _XKeyEvent),
        ("xbutton", _XButtonEvent),
        ("xmotion", _XMotionEvent),
        ("pad", ctypes.c_long * 24),
    ]


class _XColor(ctypes.Structure):
    _fields_ = [
        ("pixel", ctypes.c_ulong),
        ("red", ctypes.c_ushort),
        ("green", ctypes.c_ushort),
        ("blue", ctypes.c_ushort),
        ("flags", ctypes.c_byte),
        ("pad", ctypes.c_byte),
    ]


def parse_x11_hotkey(spec: str) -> Tuple[int, str]:
    """Parse 'ctrl+alt+g' into (modifier_mask, keysym_name)."""
    if not spec or not isinstance(spec, str):
        return (0, "")
    mods = 0
    key_name = ""
    for raw in spec.lower().replace(" ", "").split("+"):
        if raw in ("ctrl", "control"):
            mods |= _CONTROL_MASK
        elif raw == "alt":
            mods |= _MOD1_MASK
        elif raw == "shift":
            mods |= _SHIFT_MASK
        elif raw in ("win", "super", "meta"):
            mods |= _MOD4_MASK
        elif raw in _KEYSYM_MAP:
            key_name = _KEYSYM_MAP[raw]
    return (mods, key_name)


class LinuxMouseCaptureBackend(MouseCaptureBackend):
    """Captures physical X11 mouse input via XGrabPointer + XGrabKey only while active."""

    _TOGGLE_FALLBACKS = ("ctrl+alt+g", "ctrl+alt+space", "ctrl+alt+f12", "ctrl+shift+f12")
    _EMERGENCY_FALLBACKS = ("ctrl+alt+escape", "ctrl+shift+escape", "ctrl+alt+backspace")

    def __init__(
        self,
        display_server: str = "",
        toggle_hotkey: str = "ctrl+alt+g",
        emergency_hotkey: str = "ctrl+alt+escape",
    ) -> None:
        self._display_server = display_server or os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
        self._display_name = os.environ.get("DISPLAY", "")
        self._toggle_hotkey_pref = toggle_hotkey
        self._emerg_hotkey_pref = emergency_hotkey
        self.active_toggle_hotkey = toggle_hotkey
        self.active_emergency_hotkey = emergency_hotkey

        self._x11: Any = None
        self._available = False
        self._init_x11_lib()

        self._thread: Optional[threading.Thread] = None
        self._ready_event = threading.Event()
        self._started = False
        self._captured = False
        self._pipe_r: int = -1
        self._pipe_w: int = -1

        self._anchor_x = 400
        self._anchor_y = 300
        self._saved_x = 400
        self._saved_y = 300

        self._on_toggle: Optional[Callable[[], None]] = None
        self._on_emergency: Optional[Callable[[], None]] = None
        self._on_move_delta: Optional[Callable[[int, int], None]] = None
        self._on_button: Optional[Callable[[str], None]] = None

        atexit.register(self.stop)

    def _init_x11_lib(self) -> None:
        if self._display_server == "wayland" and not self._display_name:
            return
        if not self._display_name:
            return
        try:
            x11 = ctypes.CDLL("libX11.so.6")
        except OSError:
            return

        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
        x11.XCloseDisplay.restype = ctypes.c_int
        x11.XDefaultScreen.argtypes = [ctypes.c_void_p]
        x11.XDefaultScreen.restype = ctypes.c_int
        x11.XRootWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XRootWindow.restype = ctypes.c_ulong
        x11.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XDisplayWidth.restype = ctypes.c_int
        x11.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XDisplayHeight.restype = ctypes.c_int
        x11.XConnectionNumber.argtypes = [ctypes.c_void_p]
        x11.XConnectionNumber.restype = ctypes.c_int
        x11.XPending.argtypes = [ctypes.c_void_p]
        x11.XPending.restype = ctypes.c_int
        x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.POINTER(_XEvent)]
        x11.XNextEvent.restype = ctypes.c_int
        x11.XFlush.argtypes = [ctypes.c_void_p]
        x11.XFlush.restype = ctypes.c_int
        x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x11.XSync.restype = ctypes.c_int
        x11.XStringToKeysym.argtypes = [ctypes.c_char_p]
        x11.XStringToKeysym.restype = ctypes.c_ulong
        x11.XKeysymToKeycode.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XKeysymToKeycode.restype = ctypes.c_ubyte
        x11.XGrabKey.argtypes = [
            ctypes.c_void_p,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
        ]
        x11.XGrabKey.restype = ctypes.c_int
        x11.XUngrabKey.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_uint, ctypes.c_ulong]
        x11.XUngrabKey.restype = ctypes.c_int
        x11.XGrabPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
        ]
        x11.XGrabPointer.restype = ctypes.c_int
        x11.XUngrabPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XUngrabPointer.restype = ctypes.c_int
        x11.XWarpPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
            ctypes.c_int,
            ctypes.c_int,
        ]
        x11.XWarpPointer.restype = ctypes.c_int
        x11.XQueryPointer.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_uint),
        ]
        x11.XQueryPointer.restype = ctypes.c_int
        x11.XCreateBitmapFromData.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_char_p,
            ctypes.c_uint,
            ctypes.c_uint,
        ]
        x11.XCreateBitmapFromData.restype = ctypes.c_ulong
        x11.XCreatePixmapCursor.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.POINTER(_XColor),
            ctypes.POINTER(_XColor),
            ctypes.c_uint,
            ctypes.c_uint,
        ]
        x11.XCreatePixmapCursor.restype = ctypes.c_ulong
        x11.XFreePixmap.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XFreePixmap.restype = ctypes.c_int
        x11.XFreeCursor.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x11.XFreeCursor.restype = ctypes.c_int

        # Verify display can actually be opened
        test_dpy = x11.XOpenDisplay(self._display_name.encode("utf-8"))
        if not test_dpy:
            return
        x11.XCloseDisplay(test_dpy)
        self._x11 = x11
        self._available = True

    @property
    def available(self) -> bool:
        return self._available

    @property
    def is_captured(self) -> bool:
        return self._captured

    def _send_pipe(self, code: bytes) -> bool:
        if self._pipe_w < 0:
            return False
        try:
            os.write(self._pipe_w, code)
            return True
        except OSError:
            return False

    def start(
        self,
        on_toggle: Callable[[], None],
        on_emergency_release: Callable[[], None],
        on_move_delta: Callable[[int, int], None],
        on_button: Callable[[str], None],
    ) -> bool:
        if not self._available:
            logger.info(
                "Linux Mouse Bridge capture backend unavailable (display=%s).",
                self._display_server or "unknown",
            )
            return False
        if self._started:
            return True

        self._on_toggle = on_toggle
        self._on_emergency = on_emergency_release
        self._on_move_delta = on_move_delta
        self._on_button = on_button
        self._pipe_r, self._pipe_w = os.pipe()
        self._ready_event.clear()

        self._thread = threading.Thread(target=self._pump_thread, name="carddeck-x11-mouse", daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=2.0)
        return self._started

    def set_captured(self, captured: bool) -> bool:
        if not self._started:
            return False
        return self._send_pipe(b"1" if captured else b"0")

    def stop(self) -> None:
        if not self._started and self._thread is None:
            return
        self._send_pipe(b"Q")
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)
        self._thread = None
        for fd_attr in ("_pipe_r", "_pipe_w"):
            fd = getattr(self, fd_attr, -1)
            if fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
                setattr(self, fd_attr, -1)
        self._started = False
        self._captured = False

    def _create_blank_cursor(self, dpy: int, root: int) -> int:
        zero = b"\x00"
        pix = self._x11.XCreateBitmapFromData(dpy, root, zero, 1, 1)
        if not pix:
            return 0
        black = _XColor()
        cur = self._x11.XCreatePixmapCursor(dpy, pix, pix, ctypes.byref(black), ctypes.byref(black), 0, 0)
        self._x11.XFreePixmap(dpy, pix)
        return int(cur)

    def _grab_hotkey(self, dpy: int, root: int, spec: str) -> Optional[Tuple[int, int]]:
        mods, ks_name = parse_x11_hotkey(spec)
        if not ks_name:
            return None
        ks = int(self._x11.XStringToKeysym(ks_name.encode("ascii")))
        if not ks:
            return None
        kc = int(self._x11.XKeysymToKeycode(dpy, ks))
        if not kc:
            return None
        for extra in _IGNORED_LOCK_MASKS:
            self._x11.XGrabKey(dpy, kc, mods | extra, root, 0, _GRAB_MODE_ASYNC, _GRAB_MODE_ASYNC)
        return (mods, kc)

    def _ungrab_hotkey(self, dpy: int, root: int, binding: Optional[Tuple[int, int]]) -> None:
        if binding is None:
            return
        mods, kc = binding
        for extra in _IGNORED_LOCK_MASKS:
            try:
                self._x11.XUngrabKey(dpy, kc, mods | extra, root)
            except Exception:
                pass

    def _grab_pointer(self, dpy: int, screen: int, root: int, blank_cursor: int) -> None:
        if self._captured:
            return
        r_ret, c_ret = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), ctypes.c_int()
        mask = ctypes.c_uint()
        if self._x11.XQueryPointer(
            dpy, root, ctypes.byref(r_ret), ctypes.byref(c_ret),
            ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx), ctypes.byref(wy), ctypes.byref(mask)
        ):
            self._saved_x = int(rx.value)
            self._saved_y = int(ry.value)

        self._anchor_x = max(200, int(self._x11.XDisplayWidth(dpy, screen) or 1280) // 2)
        self._anchor_y = max(200, int(self._x11.XDisplayHeight(dpy, screen) or 720) // 2)

        ev_mask = _BUTTON_PRESS_MASK | _BUTTON_RELEASE_MASK | _POINTER_MOTION_MASK
        status = self._x11.XGrabPointer(
            dpy,
            root,
            0,
            ev_mask,
            _GRAB_MODE_ASYNC,
            _GRAB_MODE_ASYNC,
            root,
            blank_cursor,
            _CURRENT_TIME,
        )
        if status != _GRAB_SUCCESS:
            logger.warning("XGrabPointer failed (status=%d)", status)
            self._captured = False
            return
        self._x11.XWarpPointer(dpy, 0, root, 0, 0, 0, 0, self._anchor_x, self._anchor_y)
        self._x11.XFlush(dpy)
        self._captured = True
        logger.info("Linux X11 mouse captured for Mouse Bridge (anchor=%d,%d)", self._anchor_x, self._anchor_y)

    def _ungrab_pointer(self, dpy: int, root: int) -> None:
        was_captured = self._captured
        self._captured = False
        if was_captured:
            try:
                self._x11.XUngrabPointer(dpy, _CURRENT_TIME)
                self._x11.XWarpPointer(dpy, 0, root, 0, 0, 0, 0, self._saved_x, self._saved_y)
                self._x11.XFlush(dpy)
            except Exception:
                pass
            logger.info("Linux X11 mouse capture released (restored=%d,%d)", self._saved_x, self._saved_y)

    def _pump_thread(self) -> None:
        dpy = self._x11.XOpenDisplay(self._display_name.encode("utf-8"))
        if not dpy:
            self._started = False
            self._ready_event.set()
            return

        screen = self._x11.XDefaultScreen(dpy)
        root = self._x11.XRootWindow(dpy, screen)
        blank_cursor = self._create_blank_cursor(dpy, root)
        x11_fd = int(self._x11.XConnectionNumber(dpy))

        toggle_bind = self._grab_hotkey(dpy, root, self._toggle_hotkey_pref)
        emerg_bind = self._grab_hotkey(dpy, root, self._emerg_hotkey_pref)
        self.active_toggle_hotkey = self._toggle_hotkey_pref
        self.active_emergency_hotkey = self._emerg_hotkey_pref
        self._x11.XSync(dpy, 0)

        if toggle_bind:
            logger.info("Registered Linux X11 Mouse Bridge toggle hotkey: %s", self.active_toggle_hotkey)
        if emerg_bind:
            logger.info("Registered Linux X11 Mouse Bridge emergency hotkey: %s", self.active_emergency_hotkey)

        self._started = bool(toggle_bind or emerg_bind)
        self._ready_event.set()

        ev = _XEvent()
        mask_relevant = _SHIFT_MASK | _CONTROL_MASK | _MOD1_MASK | _MOD4_MASK
        try:
            running = self._started
            while running:
                while self._x11.XPending(dpy) > 0:
                    self._x11.XNextEvent(dpy, ctypes.byref(ev))
                    etype = ev.type
                    if etype == _KEY_PRESS:
                        kc = int(ev.xkey.keycode)
                        mods = int(ev.xkey.state) & mask_relevant
                        if emerg_bind and kc == emerg_bind[1] and mods == emerg_bind[0]:
                            self._ungrab_pointer(dpy, root)
                            if self._on_emergency is not None:
                                self._on_emergency()
                        elif toggle_bind and kc == toggle_bind[1] and mods == toggle_bind[0]:
                            if self._on_toggle is not None:
                                self._on_toggle()
                    elif self._captured and etype == _MOTION_NOTIFY:
                        dx = int(ev.xmotion.x_root - self._anchor_x)
                        dy = int(ev.xmotion.y_root - self._anchor_y)
                        if dx != 0 or dy != 0:
                            if self._on_move_delta is not None:
                                self._on_move_delta(dx, dy)
                            self._x11.XWarpPointer(dpy, 0, root, 0, 0, 0, 0, self._anchor_x, self._anchor_y)
                            self._x11.XFlush(dpy)
                    elif self._captured and etype == _BUTTON_PRESS:
                        if int(ev.xbutton.button) == 1 and self._on_button is not None:
                            self._on_button("down")
                    elif self._captured and etype == _BUTTON_RELEASE:
                        if int(ev.xbutton.button) == 1 and self._on_button is not None:
                            self._on_button("up")

                rlist, _, _ = select.select([x11_fd, self._pipe_r], [], [], 0.5)
                if self._pipe_r in rlist:
                    data = os.read(self._pipe_r, 64)
                    for b in data:
                        if b == ord("Q"):
                            running = False
                            break
                        if b == ord("1"):
                            self._grab_pointer(dpy, screen, root, blank_cursor)
                        elif b == ord("0"):
                            self._ungrab_pointer(dpy, root)
        finally:
            self._ungrab_pointer(dpy, root)
            self._ungrab_hotkey(dpy, root, toggle_bind)
            self._ungrab_hotkey(dpy, root, emerg_bind)
            if blank_cursor:
                try:
                    self._x11.XFreeCursor(dpy, blank_cursor)
                except Exception:
                    pass
            try:
                self._x11.XCloseDisplay(dpy)
            except Exception:
                pass
            self._started = False
