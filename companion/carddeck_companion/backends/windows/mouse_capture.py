"""Windows low-level mouse capture & global hotkey backend for CardDeck Mouse Bridge.

Design guarantees:
- Zero CPU overhead while inactive: uses Win32 RegisterHotKey (no keyboard hook) and
  does NOT install WH_MOUSE_LL until capture is actually active.
- While captured: WH_MOUSE_LL freezes the PC cursor at an interior anchor point, computes
  unbounded relative (dx, dy) deltas, swallows mouse clicks/moves so zero accidental
  clicks reach the Windows desktop, and restores the original cursor position on release.
- Safety guarantees:
  * Dedicated emergency release hotkey (default Ctrl+Alt+Esc) works even if tablet is offline.
  * Hidden message window listens for WM_POWERBROADCAST (PC suspend) to release immediately.
  * atexit + OS kernel hook cleanup guarantee mouse returns to PC if companion crashes/exits.
"""

from __future__ import annotations

import atexit
import ctypes
from ctypes import wintypes
import logging
import threading
from typing import Any, Callable, Dict, Optional, Tuple

from ..base import MouseCaptureBackend

logger = logging.getLogger("carddeck.windows.mouse")

_WH_MOUSE_LL = 14
_LLMHF_INJECTED = 0x00000001
_CARDDECK_POCKET_EXTRA_INFO = 0x4344504B  # 'CDPK' synthetic Pocket Remote marker
_WM_MOUSEMOVE = 0x0200
_WM_LBUTTONDOWN = 0x0201
_WM_LBUTTONUP = 0x0202
_WM_RBUTTONDOWN = 0x0204
_WM_RBUTTONUP = 0x0205
_WM_MBUTTONDOWN = 0x0207
_WM_MBUTTONUP = 0x0208
_WM_MOUSEWHEEL = 0x020A
_WM_MOUSEHWHEEL = 0x020E

_WM_HOTKEY = 0x0312
_WM_POWERBROADCAST = 0x0218
_PBT_APMSUSPEND = 0x0004
_WM_QUIT = 0x0012
_WM_APP = 0x8000
_WM_APP_CAPTURE_ON = _WM_APP + 1
_WM_APP_CAPTURE_OFF = _WM_APP + 2
_WM_APP_STOP = _WM_APP + 3

_MOD_ALT = 0x0001
_MOD_CONTROL = 0x0002
_MOD_SHIFT = 0x0004
_MOD_WIN = 0x0008
_MOD_NOREPEAT = 0x4000

_HOTKEY_ID_TOGGLE = 1
_HOTKEY_ID_EMERGENCY = 2

_SM_CXSCREEN = 0
_SM_CYSCREEN = 1

_VK_TABLE: Dict[str, int] = {
    "esc": 0x1B,
    "escape": 0x1B,
    "pause": 0x13,
    "scrolllock": 0x91,
    "space": 0x20,
    "tab": 0x09,
    "enter": 0x0D,
    "backspace": 0x08,
    "home": 0x24,
    "end": 0x23,
    "insert": 0x2D,
    "delete": 0x2E,
}
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _VK_TABLE[_ch] = ord(_ch.upper())
for _d in "0123456789":
    _VK_TABLE[_d] = ord(_d)
for _i in range(1, 13):
    _VK_TABLE[f"f{_i}"] = 0x6F + _i


def parse_win32_hotkey(spec: str, default: Tuple[int, int]) -> Tuple[int, int]:
    """Parse 'ctrl+alt+m' into (modifiers, vk_code)."""
    if not spec or not isinstance(spec, str):
        return default
    mods = _MOD_NOREPEAT
    vk = 0
    for raw in spec.lower().replace(" ", "").split("+"):
        if raw in ("ctrl", "control"):
            mods |= _MOD_CONTROL
        elif raw == "alt":
            mods |= _MOD_ALT
        elif raw == "shift":
            mods |= _MOD_SHIFT
        elif raw in ("win", "super", "meta"):
            mods |= _MOD_WIN
        elif raw in _VK_TABLE:
            vk = _VK_TABLE[raw]
    if vk == 0:
        return default
    return (mods, vk)


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", _POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


_HOOKPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t)
_WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t)


class _WNDCLASSEXW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("style", wintypes.UINT),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HICON),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
        ("hIconSm", wintypes.HICON),
    ]


class WindowsMouseCaptureBackend(MouseCaptureBackend):
    """Captures physical Windows mouse input via WH_MOUSE_LL only while active."""

    _TOGGLE_FALLBACKS = ("ctrl+alt+g", "ctrl+alt+space", "ctrl+alt+f12", "ctrl+shift+f12")
    _EMERGENCY_FALLBACKS = ("ctrl+alt+escape", "ctrl+shift+escape", "ctrl+alt+backspace")

    def __init__(
        self,
        toggle_hotkey: str = "ctrl+alt+g",
        emergency_hotkey: str = "ctrl+alt+escape",
    ) -> None:
        self._toggle_hotkey_pref = toggle_hotkey
        self._emerg_hotkey_pref = emergency_hotkey
        self.active_toggle_hotkey = toggle_hotkey
        self.active_emergency_hotkey = emergency_hotkey

        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._configure_win32_signatures()

        self._thread: Optional[threading.Thread] = None
        self._thread_id: int = 0
        self._ready_event = threading.Event()
        self._started = False
        self._captured = False
        self._hook_handle: Optional[int] = None
        self._hwnd: Optional[int] = None

        self._anchor_x = 400
        self._anchor_y = 300
        self._saved_x = 400
        self._saved_y = 300

        self._on_toggle: Optional[Callable[[], None]] = None
        self._on_emergency: Optional[Callable[[], None]] = None
        self._on_move_delta: Optional[Callable[[int, int], None]] = None
        self._on_button: Optional[Callable[[str], None]] = None

        # Keep C callback references alive for GC safety
        self._hook_cb = _HOOKPROC(self._mouse_hook_proc)
        self._wnd_cb = _WNDPROC(self._wnd_proc)
        atexit.register(self.stop)

    def _configure_win32_signatures(self) -> None:
        u = self._user32
        k = self._kernel32

        u.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, ctypes.c_void_p, wintypes.DWORD]
        u.SetWindowsHookExW.restype = ctypes.c_void_p

        u.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
        u.UnhookWindowsHookEx.restype = wintypes.BOOL

        u.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_size_t, ctypes.c_ssize_t]
        u.CallNextHookEx.restype = ctypes.c_ssize_t

        u.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
        u.RegisterHotKey.restype = wintypes.BOOL

        u.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        u.UnregisterHotKey.restype = wintypes.BOOL

        u.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        u.GetMessageW.restype = ctypes.c_int

        u.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u.TranslateMessage.restype = wintypes.BOOL

        u.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        u.DispatchMessageW.restype = ctypes.c_ssize_t

        u.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        u.PostThreadMessageW.restype = wintypes.BOOL

        u.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
        u.GetCursorPos.restype = wintypes.BOOL

        u.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
        u.SetCursorPos.restype = wintypes.BOOL

        u.GetSystemMetrics.argtypes = [ctypes.c_int]
        u.GetSystemMetrics.restype = ctypes.c_int

        u.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t]
        u.DefWindowProcW.restype = ctypes.c_ssize_t

        u.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
        u.RegisterClassExW.restype = wintypes.ATOM

        u.CreateWindowExW.argtypes = [
            wintypes.DWORD,
            wintypes.LPCWSTR,
            wintypes.LPCWSTR,
            wintypes.DWORD,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_int,
            wintypes.HWND,
            wintypes.HMENU,
            wintypes.HINSTANCE,
            ctypes.c_void_p,
        ]
        u.CreateWindowExW.restype = wintypes.HWND

        u.DestroyWindow.argtypes = [wintypes.HWND]
        u.DestroyWindow.restype = wintypes.BOOL

        k.GetCurrentThreadId.argtypes = []
        k.GetCurrentThreadId.restype = wintypes.DWORD

        k.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        k.GetModuleHandleW.restype = ctypes.c_void_p

    @property
    def available(self) -> bool:
        return True

    @property
    def is_captured(self) -> bool:
        return self._captured

    def start(
        self,
        on_toggle: Callable[[], None],
        on_emergency_release: Callable[[], None],
        on_move_delta: Callable[[int, int], None],
        on_button: Callable[[str], None],
    ) -> bool:
        if self._started:
            return True
        self._on_toggle = on_toggle
        self._on_emergency = on_emergency_release
        self._on_move_delta = on_move_delta
        self._on_button = on_button
        self._ready_event.clear()

        self._thread = threading.Thread(target=self._pump_thread, name="carddeck-mouse-hook", daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=2.0)
        return self._started

    def set_captured(self, captured: bool) -> bool:
        if not self._started or not self._thread_id:
            return False
        msg_id = _WM_APP_CAPTURE_ON if captured else _WM_APP_CAPTURE_OFF
        return bool(self._user32.PostThreadMessageW(self._thread_id, msg_id, 0, 0))

    def stop(self) -> None:
        if not self._started and self._thread is None:
            return
        if self._thread_id:
            try:
                self._user32.PostThreadMessageW(self._thread_id, _WM_APP_STOP, 0, 0)
            except Exception:
                pass
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(timeout=2.0)
        self._thread = None
        self._thread_id = 0
        self._started = False
        self._captured = False

    def _wnd_proc(self, hwnd: int, msg: int, wparam: int, lparam: int) -> int:
        if msg == _WM_POWERBROADCAST and wparam == _PBT_APMSUSPEND:
            if self._captured:
                self._uninstall_mouse_hook()
                if self._on_emergency is not None:
                    self._on_emergency()
        return self._user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _mouse_hook_proc(self, ncode: int, wparam: int, lparam: int) -> int:
        if ncode >= 0 and self._captured:
            info = ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
            # Anti-loop guard: never treat Pocket Remote synthetic SendInput events as physical mouse input
            if (info.flags & _LLMHF_INJECTED) or info.dwExtraInfo == _CARDDECK_POCKET_EXTRA_INFO:
                return self._user32.CallNextHookEx(self._hook_handle, ncode, wparam, lparam)
            if wparam == _WM_MOUSEMOVE:
                dx = int(info.pt.x - self._anchor_x)
                dy = int(info.pt.y - self._anchor_y)
                if (dx != 0 or dy != 0) and self._on_move_delta is not None:
                    self._on_move_delta(dx, dy)
                return 1
            if wparam == _WM_LBUTTONDOWN:
                if self._on_button is not None:
                    self._on_button("down")
                return 1
            if wparam == _WM_LBUTTONUP:
                if self._on_button is not None:
                    self._on_button("up")
                return 1
            if wparam in (
                _WM_RBUTTONDOWN,
                _WM_RBUTTONUP,
                _WM_MBUTTONDOWN,
                _WM_MBUTTONUP,
                _WM_MOUSEWHEEL,
                _WM_MOUSEHWHEEL,
            ):
                return 1
        return self._user32.CallNextHookEx(self._hook_handle, ncode, wparam, lparam)

    def _install_mouse_hook(self) -> None:
        if self._hook_handle:
            self._captured = True
            return
        pt = _POINT()
        if self._user32.GetCursorPos(ctypes.byref(pt)):
            self._saved_x = int(pt.x)
            self._saved_y = int(pt.y)
        cx = max(200, int(self._user32.GetSystemMetrics(_SM_CXSCREEN) or 1280) // 2)
        cy = max(200, int(self._user32.GetSystemMetrics(_SM_CYSCREEN) or 720) // 2)
        self._anchor_x = cx
        self._anchor_y = cy
        self._user32.SetCursorPos(cx, cy)

        hmod = self._kernel32.GetModuleHandleW(None)
        hook = self._user32.SetWindowsHookExW(_WH_MOUSE_LL, self._hook_cb, hmod, 0)
        if not hook:
            err = ctypes.get_last_error()
            logger.warning("Failed to install WH_MOUSE_LL hook (err=%d)", err)
            self._captured = False
            return
        self._hook_handle = int(hook)
        self._captured = True
        logger.info("Windows mouse captured for Mouse Bridge (anchor=%d,%d)", cx, cy)

    def _uninstall_mouse_hook(self) -> None:
        was_captured = self._captured or bool(self._hook_handle)
        self._captured = False
        if self._hook_handle:
            try:
                self._user32.UnhookWindowsHookEx(self._hook_handle)
            except Exception:
                pass
            self._hook_handle = None
        if was_captured:
            try:
                self._user32.SetCursorPos(self._saved_x, self._saved_y)
            except Exception:
                pass
            logger.info("Windows mouse capture released (restored=%d,%d)", self._saved_x, self._saved_y)

    def _create_power_window(self) -> Optional[int]:
        try:
            hinst = self._kernel32.GetModuleHandleW(None)
            cls_name = f"CardDeckMouseBridgeWnd_{self._thread_id}"
            wc = _WNDCLASSEXW()
            wc.cbSize = ctypes.sizeof(_WNDCLASSEXW)
            wc.lpfnWndProc = self._wnd_cb
            wc.hInstance = hinst
            wc.lpszClassName = cls_name
            self._user32.RegisterClassExW(ctypes.byref(wc))
            hwnd = self._user32.CreateWindowExW(
                0, cls_name, "CardDeckMouseBridge", 0, 0, 0, 0, 0, None, None, hinst, None
            )
            return int(hwnd) if hwnd else None
        except Exception as exc:
            logger.debug("Power-broadcast helper window skipped: %s", exc)
            return None

    def _register_with_fallback(self, hotkey_id: int, preferred: str, fallbacks: Tuple[str, ...]) -> Tuple[bool, str]:
        candidates = [preferred] + [f for f in fallbacks if f != preferred]
        for spec_str in candidates:
            mods, vk = parse_win32_hotkey(spec_str, (0, 0))
            if vk == 0:
                continue
            if self._user32.RegisterHotKey(None, hotkey_id, mods, vk):
                return (True, spec_str)
            err = ctypes.get_last_error()
            logger.debug("Hotkey %s unavailable (err=%d), trying fallback...", spec_str, err)
        return (False, preferred)

    def _pump_thread(self) -> None:
        self._thread_id = int(self._kernel32.GetCurrentThreadId())
        self._hwnd = self._create_power_window()

        ok_toggle, bound_toggle = self._register_with_fallback(
            _HOTKEY_ID_TOGGLE, self._toggle_hotkey_pref, self._TOGGLE_FALLBACKS
        )
        ok_emerg, bound_emerg = self._register_with_fallback(
            _HOTKEY_ID_EMERGENCY, self._emerg_hotkey_pref, self._EMERGENCY_FALLBACKS
        )
        self.active_toggle_hotkey = bound_toggle
        self.active_emergency_hotkey = bound_emerg

        if ok_toggle:
            logger.info("Registered Mouse Bridge toggle hotkey: %s", bound_toggle)
        else:
            logger.warning("Could not register any Mouse Bridge toggle hotkey.")
        if ok_emerg:
            logger.info("Registered Mouse Bridge emergency hotkey: %s", bound_emerg)
        else:
            logger.warning("Could not register any Mouse Bridge emergency hotkey.")

        self._started = ok_toggle or ok_emerg
        self._ready_event.set()

        msg = wintypes.MSG()
        try:
            while self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                m = msg.message
                if m == _WM_APP_STOP:
                    break
                if m == _WM_APP_CAPTURE_ON:
                    self._install_mouse_hook()
                elif m == _WM_APP_CAPTURE_OFF:
                    self._uninstall_mouse_hook()
                elif m == _WM_HOTKEY:
                    hid = int(msg.wParam)
                    if hid == _HOTKEY_ID_EMERGENCY:
                        self._uninstall_mouse_hook()
                        if self._on_emergency is not None:
                            self._on_emergency()
                    elif hid == _HOTKEY_ID_TOGGLE:
                        if self._on_toggle is not None:
                            self._on_toggle()
                else:
                    self._user32.TranslateMessage(ctypes.byref(msg))
                    self._user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            self._uninstall_mouse_hook()
            try:
                self._user32.UnregisterHotKey(None, _HOTKEY_ID_TOGGLE)
                self._user32.UnregisterHotKey(None, _HOTKEY_ID_EMERGENCY)
            except Exception:
                pass
            if self._hwnd:
                try:
                    self._user32.DestroyWindow(self._hwnd)
                except Exception:
                    pass
                self._hwnd = None
            self._started = False
