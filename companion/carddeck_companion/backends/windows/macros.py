"""Windows locally-authorized macro executor (100% direct OS execution, zero Cardputer dependency)."""

from __future__ import annotations

import ctypes
import logging
import os
import subprocess
import threading
import time
import webbrowser
from ctypes import POINTER, cast
from pathlib import Path
from typing import Any, Dict, List

import comtypes
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

from ...protocol import keys_to_hid_chord
from ..base import MacroBackend, MacroRegistry, MacroResult

logger = logging.getLogger("carddeck.windows.macros")

_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002

_VK_MAP: Dict[str, int] = {
    "ctrl": 0x11,
    "control": 0x11,
    "lctrl": 0xA2,
    "shift": 0x10,
    "lshift": 0xA0,
    "alt": 0x12,
    "lalt": 0xA4,
    "win": 0x5B,
    "lwin": 0x5B,
    "super": 0x5B,
    "meta": 0x5B,
    "tab": 0x09,
    "enter": 0x0D,
    "return": 0x0D,
    "esc": 0x1B,
    "escape": 0x1B,
    "space": 0x20,
    "backspace": 0x08,
    "delete": 0x2E,
    "del": 0x2E,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "home": 0x24,
    "end": 0x23,
    "pgup": 0x21,
    "pgdn": 0x22,
    "prtsc": 0x2C,
    "printscreen": 0x2C,
}
for _i in range(1, 13):
    _VK_MAP[f"f{_i}"] = 0x6F + _i
for _ch in "abcdefghijklmnopqrstuvwxyz":
    _VK_MAP[_ch] = ord(_ch.upper())
for _d in "0123456789":
    _VK_MAP[_d] = ord(_d)

_EXTENDED_VKS = {0x5B, 0x5C, 0x25, 0x26, 0x27, 0x28, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x2C}


def _send_vk_chord(keys: List[str]) -> bool:
    vks: List[int] = []
    for raw in keys:
        vk = _VK_MAP.get(str(raw).strip().lower())
        if vk is None:
            return False
        vks.append(vk)
    if not vks:
        return False

    user32 = ctypes.windll.user32
    for vk in vks:
        flags = _KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0
        user32.keybd_event(vk, 0, flags, 0)
        time.sleep(0.012)
    time.sleep(0.025)
    for vk in reversed(vks):
        flags = (_KEYEVENTF_EXTENDEDKEY if vk in _EXTENDED_VKS else 0) | _KEYEVENTF_KEYUP
        user32.keybd_event(vk, 0, flags, 0)
        time.sleep(0.012)
    return True


class WindowsMacroBackend(MacroBackend):
    """Executes ONLY locally pre-authorized macros defined in config/macros.json.

    All actions execute directly on Windows via native OS APIs (pycaw, LockWorkStation,
    ms-screenclip:, keybd_event, subprocess without shell=True) so Remote Display works
    with zero Cardputer or Bluetooth dependency.
    """

    def __init__(self, config_dir: Path) -> None:
        self._repo_root = config_dir.parent
        self._registry = MacroRegistry(config_dir / "macros.json", os_name="windows")
        self._lock = threading.Lock()

    def reload_if_changed(self) -> bool:
        with self._lock:
            return self._registry.reload(force=False)

    def get_protocol_pages(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._registry.export_protocol_pages()

    def get_rich_pages(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._registry.export_rich_pages()

    def _toggle_mic_mute(self) -> MacroResult:
        try:
            try:
                comtypes.CoInitialize()
            except Exception:
                pass
            mic = AudioUtilities.GetMicrophone()
            if mic is None:
                return MacroResult(False, "NO MIC")
            iface = mic.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            vol = cast(iface, POINTER(IAudioEndpointVolume))
            cur = bool(vol.GetMute())
            nxt = not cur
            vol.SetMute(1 if nxt else 0, None)
            return MacroResult(True, "MIC:MUTED" if nxt else "MIC:LIVE")
        except Exception as exc:
            logger.warning("Failed to toggle microphone mute: %s", exc)
            return MacroResult(False, "MIC ERR")

    def _run_authorized_script(self, target: str) -> MacroResult:
        if not target:
            return MacroResult(False, "NO SCRIPT")
        path = Path(target)
        if not path.is_absolute():
            path = (self._repo_root / path).resolve()
        if not path.exists() or not path.is_file():
            logger.warning("Configured script does not exist: %s", path)
            return MacroResult(False, "NO FILE")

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
            return MacroResult(True, "SCRIPT OK")
        except Exception as exc:
            logger.warning("Failed to execute script %s: %s", path, exc)
            return MacroResult(False, "EXEC ERR")

    def execute(self, macro_id: str, allow_hid: bool = True) -> MacroResult:
        with self._lock:
            self._registry.reload(force=False)
            entry = self._registry.get(macro_id)
            if entry is None:
                logger.warning("Rejected unauthorized or unknown macro id: %r", macro_id)
                return MacroResult(False, "UNKNOWN")
            mtype = entry["type"]
            target = self._registry.resolve_target(entry)
            entry_copy = dict(entry)

        try:
            if mtype == "mic_mute":
                return self._toggle_mic_mute()

            if mtype == "lock_screen":
                if allow_hid:
                    return MacroResult(True, "LOCK PC", hid_chord=keys_to_hid_chord(["win", "l"]))
                ok = bool(ctypes.windll.user32.LockWorkStation())
                return MacroResult(ok, "LOCK PC" if ok else "LOCK ERR")

            if mtype == "screenshot":
                if allow_hid:
                    return MacroResult(True, "SNIPPING", hid_chord=keys_to_hid_chord(["win", "shift", "s"]))
                os.startfile("ms-screenclip:")  # type: ignore[attr-defined]
                return MacroResult(True, "SNIPPING")

            if mtype == "switch_window":
                if allow_hid:
                    return MacroResult(True, "ALT+TAB", hid_chord=keys_to_hid_chord(["alt", "tab"]))
                ok = _send_vk_chord(["alt", "tab"])
                return MacroResult(ok, "ALT+TAB" if ok else "KEY ERR")

            if mtype == "desktop_prev":
                if allow_hid:
                    return MacroResult(True, "DESK <", hid_chord=keys_to_hid_chord(["win", "ctrl", "left"]))
                ok = _send_vk_chord(["win", "ctrl", "left"])
                return MacroResult(ok, "DESK <" if ok else "KEY ERR")

            if mtype == "desktop_next":
                if allow_hid:
                    return MacroResult(True, "DESK >", hid_chord=keys_to_hid_chord(["win", "ctrl", "right"]))
                ok = _send_vk_chord(["win", "ctrl", "right"])
                return MacroResult(ok, "DESK >" if ok else "KEY ERR")

            if mtype == "hotkey":
                keys = entry_copy.get("keys", [])
                if not isinstance(keys, list) or not keys:
                    return MacroResult(False, "BAD KEYS")
                if allow_hid:
                    chord = keys_to_hid_chord([str(k) for k in keys])
                    if chord is None:
                        return MacroResult(False, "BAD KEYS")
                    return MacroResult(True, "HOTKEY OK", hid_chord=chord)
                ok = _send_vk_chord([str(k) for k in keys])
                return MacroResult(ok, "HOTKEY OK" if ok else "BAD KEYS")

            if mtype == "open_app":
                if not target:
                    return MacroResult(False, "NO TARGET")
                args = entry_copy.get("args", [])
                cmd = [target] + ([str(a) for a in args] if isinstance(args, list) else [])
                subprocess.Popen(cmd, shell=False)
                return MacroResult(True, "LAUNCHED")

            if mtype == "open_url":
                if not target:
                    return MacroResult(False, "NO URL")
                low = target.lower()
                if low.startswith(("http://", "https://")):
                    webbrowser.open(target)
                    return MacroResult(True, "OPENED")
                if low.startswith("ms-settings:"):
                    os.startfile(target)  # type: ignore[attr-defined]
                    return MacroResult(True, "OPENED")
                logger.warning("Blocked unsupported URL scheme in macro %s: %s", macro_id, target)
                return MacroResult(False, "BAD URL")

            if mtype == "run_script":
                return self._run_authorized_script(target)

            logger.warning("Unsupported macro type %r for %s", mtype, macro_id)
            return MacroResult(False, "BAD TYPE")
        except Exception as exc:
            logger.warning("Macro %s failed: %s", macro_id, exc)
            return MacroResult(False, "FAILED")
