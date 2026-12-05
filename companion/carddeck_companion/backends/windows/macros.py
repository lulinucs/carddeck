"""Windows locally-authorized macro executor (Win32 SendInput + pycaw mic + subprocess)."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import time
import webbrowser
from ctypes import POINTER, cast, wintypes
from pathlib import Path
from typing import Any, Dict, List, Tuple

from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

from ..base import MacroBackend, MacroRegistry

logger = logging.getLogger("carddeck.windows.macros")

# Win32 SendInput constants and structures (exact 64-bit & 32-bit layout)
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_EXTENDEDKEY = 0x0001

ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


_VK_MAP: Dict[str, int] = {
    "ctrl": 0x11,
    "lctrl": 0xA2,
    "shift": 0x10,
    "lshift": 0xA0,
    "alt": 0x12,
    "lalt": 0xA4,
    "win": 0x5B,
    "lwin": 0x5B,
    "super": 0x5B,
    "tab": 0x09,
    "enter": 0x0D,
    "esc": 0x1B,
    "space": 0x20,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "printscreen": 0x2C,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pgup": 0x21,
    "pgdn": 0x22,
}
for _i in range(1, 13):
    _VK_MAP[f"f{_i}"] = 0x6F + _i
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _VK_MAP[_ch] = ord(_ch.upper())
for _ch in "0123456789":
    _VK_MAP[_ch] = ord(_ch)

_EXTENDED_VKS = {0x21, 0x22, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2C, 0x2E, 0x5B}


def _send_key_chord(keys: List[str]) -> bool:
    vks: List[int] = []
    for k in keys:
        vk = _VK_MAP.get(str(k).strip().lower())
        if vk is None:
            logger.warning("Unknown virtual key in macro hotkey: %r", k)
            return False
        vks.append(vk)
    if not vks:
        return False

    user32 = ctypes.windll.user32

    def _emit(vk: int, key_up: bool) -> None:
        flags = KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
        if key_up:
            flags |= KEYEVENTF_KEYUP
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.union.ki = KEYBDINPUT(vk, 0, flags, 0, 0)
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    for vk in vks:
        _emit(vk, key_up=False)
        time.sleep(0.012)
    time.sleep(0.025)
    for vk in reversed(vks):
        _emit(vk, key_up=True)
        time.sleep(0.012)
    return True


class WindowsMacroBackend(MacroBackend):
    """Executes ONLY locally pre-authorized macros defined in config/macros.json."""

    def __init__(self, config_dir: Path) -> None:
        self._repo_root = config_dir.parent
        self._registry = MacroRegistry(config_dir / "macros.json", os_name="windows")

    def reload_if_changed(self) -> bool:
        return self._registry.reload(force=False)

    def get_protocol_pages(self) -> List[Dict[str, Any]]:
        return self._registry.export_protocol_pages()

    def _toggle_mic_mute(self) -> Tuple[bool, str]:
        try:
            mic = AudioUtilities.GetMicrophone()
            if mic is None:
                return (False, "NO MIC")
            iface = mic.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol = cast(iface, POINTER(IAudioEndpointVolume))
            cur = bool(vol.GetMute())
            nxt = not cur
            vol.SetMute(1 if nxt else 0, None)
            return (True, "MIC:MUTED" if nxt else "MIC:LIVE")
        except Exception as exc:
            logger.warning("Failed to toggle microphone mute: %s", exc)
            return (False, "MIC ERR")

    def _run_authorized_script(self, target: str) -> Tuple[bool, str]:
        if not target:
            return (False, "NO SCRIPT")
        path = Path(target)
        if not path.is_absolute():
            path = (self._repo_root / path).resolve()
        if not path.exists() or not path.is_file():
            logger.warning("Configured script does not exist: %s", path)
            return (False, "NO FILE")

        ext = path.suffix.lower()
        try:
            if ext == ".ps1":
                cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(path)]
            elif ext == ".py":
                cmd = ["python.exe", str(path)]
            elif ext in (".bat", ".cmd"):
                cmd = ["cmd.exe", "/c", str(path)]
            else:
                cmd = [str(path)]
            subprocess.Popen(
                cmd,
                cwd=str(path.parent),
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return (True, "SCRIPT OK")
        except Exception as exc:
            logger.warning("Failed to execute script %s: %s", path, exc)
            return (False, "EXEC ERR")

    def execute(self, macro_id: str) -> Tuple[bool, str]:
        self._registry.reload(force=False)
        entry = self._registry.get(macro_id)
        if entry is None:
            logger.warning("Rejected unauthorized or unknown macro id: %r", macro_id)
            return (False, "UNKNOWN")

        mtype = entry["type"]
        target = self._registry.resolve_target(entry)

        try:
            if mtype == "mic_mute":
                return self._toggle_mic_mute()

            if mtype == "lock_screen":
                ctypes.windll.user32.LockWorkStation()
                return (True, "LOCKED")

            if mtype == "screenshot":
                ok = _send_key_chord(["win", "shift", "s"])
                return (ok, "SNIPPING" if ok else "KEY ERR")

            if mtype == "switch_window":
                ok = _send_key_chord(["alt", "tab"])
                return (ok, "ALT+TAB" if ok else "KEY ERR")

            if mtype == "desktop_prev":
                ok = _send_key_chord(["win", "ctrl", "left"])
                return (ok, "DESK <" if ok else "KEY ERR")

            if mtype == "desktop_next":
                ok = _send_key_chord(["win", "ctrl", "right"])
                return (ok, "DESK >" if ok else "KEY ERR")

            if mtype == "hotkey":
                keys = entry.get("keys", [])
                if not isinstance(keys, list) or not keys:
                    return (False, "BAD KEYS")
                ok = _send_key_chord([str(k) for k in keys])
                return (ok, "HOTKEY OK" if ok else "KEY ERR")

            if mtype == "open_app":
                if not target:
                    return (False, "NO TARGET")
                args = entry.get("args", [])
                cmd = [target] + ([str(a) for a in args] if isinstance(args, list) else [])
                subprocess.Popen(cmd, shell=False)
                return (True, "LAUNCHED")

            if mtype == "open_url":
                if not target:
                    return (False, "NO URL")
                low = target.lower()
                if low.startswith(("http://", "https://")):
                    webbrowser.open(target)
                    return (True, "OPENED")
                if low.startswith("ms-settings:"):
                    os.startfile(target)  # type: ignore[attr-defined]
                    return (True, "OPENED")
                logger.warning("Blocked unsupported URL scheme in macro %s: %s", macro_id, target)
                return (False, "BAD URL")

            if mtype == "run_script":
                return self._run_authorized_script(target)

            logger.warning("Unsupported macro type %r for %s", mtype, macro_id)
            return (False, "BAD TYPE")
        except Exception as exc:
            logger.warning("Macro %s failed: %s", macro_id, exc)
            return (False, "FAILED")
