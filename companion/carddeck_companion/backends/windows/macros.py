"""Windows locally-authorized macro executor (Hardware HID chords + pycaw mic + OS launch)."""

from __future__ import annotations

import logging
import os
import subprocess
import webbrowser
from ctypes import POINTER, cast
from pathlib import Path
from typing import Any, Dict, List

from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

from ...protocol import keys_to_hid_chord
from ..base import MacroBackend, MacroRegistry, MacroResult

logger = logging.getLogger("carddeck.windows.macros")


class WindowsMacroBackend(MacroBackend):
    """Executes ONLY locally pre-authorized macros defined in config/macros.json.

    Keyboard shortcuts (Alt+Tab, Win+Shift+S, Win+Ctrl+Arrows, Win+L, hotkeys)
    return standard USB HID chords so the Cardputer itself fires them as a real
    hardware USB/BLE HID keyboard — bypassing Windows UIPI and working identically
    across sessions and Wayland/X11.
    """

    def __init__(self, config_dir: Path) -> None:
        self._repo_root = config_dir.parent
        self._registry = MacroRegistry(config_dir / "macros.json", os_name="windows")

    def reload_if_changed(self) -> bool:
        return self._registry.reload(force=False)

    def get_protocol_pages(self) -> List[Dict[str, Any]]:
        return self._registry.export_protocol_pages()

    def _toggle_mic_mute(self) -> MacroResult:
        try:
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

    def execute(self, macro_id: str) -> MacroResult:
        self._registry.reload(force=False)
        entry = self._registry.get(macro_id)
        if entry is None:
            logger.warning("Rejected unauthorized or unknown macro id: %r", macro_id)
            return MacroResult(False, "UNKNOWN")

        mtype = entry["type"]
        target = self._registry.resolve_target(entry)

        try:
            if mtype == "mic_mute":
                return self._toggle_mic_mute()

            if mtype == "lock_screen":
                chord = keys_to_hid_chord(["win", "l"])
                return MacroResult(True, "LOCK PC", hid_chord=chord)

            if mtype == "screenshot":
                chord = keys_to_hid_chord(["win", "shift", "s"])
                return MacroResult(True, "SNIPPING", hid_chord=chord)

            if mtype == "switch_window":
                chord = keys_to_hid_chord(["alt", "tab"])
                return MacroResult(True, "ALT+TAB", hid_chord=chord)

            if mtype == "desktop_prev":
                chord = keys_to_hid_chord(["win", "ctrl", "left"])
                return MacroResult(True, "DESK <", hid_chord=chord)

            if mtype == "desktop_next":
                chord = keys_to_hid_chord(["win", "ctrl", "right"])
                return MacroResult(True, "DESK >", hid_chord=chord)

            if mtype == "hotkey":
                keys = entry.get("keys", [])
                if not isinstance(keys, list) or not keys:
                    return MacroResult(False, "BAD KEYS")
                chord = keys_to_hid_chord([str(k) for k in keys])
                if chord is None:
                    return MacroResult(False, "BAD KEYS")
                return MacroResult(True, "HOTKEY OK", hid_chord=chord)

            if mtype == "open_app":
                if not target:
                    return MacroResult(False, "NO TARGET")
                args = entry.get("args", [])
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
