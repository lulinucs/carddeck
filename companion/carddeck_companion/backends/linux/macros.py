"""Linux locally-authorized macro executor (Pop!_OS 24.04 / X11 & Wayland-aware)."""

from __future__ import annotations

import logging
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from typing import Any, Dict, List, Optional

from ...protocol import keys_to_hid_chord
from ..base import MacroBackend, MacroRegistry, MacroResult
from .audio import LinuxAudioBackend
from .remote_input import LinuxRemoteInputBackend

logger = logging.getLogger("carddeck.linux.macros")


class LinuxMacroBackend(MacroBackend):
    """Executes ONLY locally pre-authorized macros defined in config/macros.json."""

    def __init__(
        self,
        config_dir: Path,
        audio_backend: Optional[LinuxAudioBackend] = None,
        display_server: str = "unknown",
    ) -> None:
        self._repo_root = config_dir.parent
        self._audio = audio_backend
        self._display_server = display_server
        self._registry = MacroRegistry(config_dir / "macros.json", os_name="linux")
        self._lock = threading.Lock()
        self._x11_input: Optional[LinuxRemoteInputBackend] = None

    def close(self) -> None:
        with self._lock:
            if self._x11_input is not None:
                self._x11_input.close()
                self._x11_input = None

    def _get_x11_input(self) -> Optional[LinuxRemoteInputBackend]:
        if self._x11_input is None:
            backend = LinuxRemoteInputBackend()
            if backend.available:
                self._x11_input = backend
        return self._x11_input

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
        if self._audio is None:
            return MacroResult(False, "NO AUDIO")
        ok, muted = self._audio.toggle_mic_mute()
        if not ok:
            return MacroResult(False, "MIC ERR")
        if muted is None:
            return MacroResult(True, "MIC TOGGLE")
        return MacroResult(True, "MIC:MUTED" if muted else "MIC:LIVE")

    def _lock_screen(self) -> MacroResult:
        if shutil.which("loginctl"):
            res = subprocess.run(["loginctl", "lock-session"], capture_output=True, timeout=3.0)
            if res.returncode == 0:
                return MacroResult(True, "LOCK PC")
        if shutil.which("xdg-screensaver"):
            res = subprocess.run(["xdg-screensaver", "lock"], capture_output=True, timeout=3.0)
            if res.returncode == 0:
                return MacroResult(True, "LOCK PC")
        return MacroResult(False, "LOCK ERR")

    def _trigger_screenshot(self) -> MacroResult:
        # Prefer GNOME interactive screenshot UI on GNOME, or COSMIC / standard screenshot apps
        for cmd in (
            ["gnome-screenshot", "-a"],
            ["cosmic-screenshot"],
            ["flameshot", "gui"],
            ["spectacle", "-r"],
        ):
            if shutil.which(cmd[0]):
                subprocess.Popen(cmd, shell=False, start_new_session=True)
                return MacroResult(True, "SCREENSHOT")
        # Fallback: PrintScreen key via X11 XTest (opens GNOME built-in interactive screenshot UI)
        inp = self._get_x11_input()
        if inp is not None and inp.send_key("prtsc"):
            return MacroResult(True, "SCREENSHOT")
        return MacroResult(False, "NO TOOL")

    def _send_keys(self, keys: List[str]) -> bool:
        inp = self._get_x11_input()
        if inp is not None:
            return inp.send_chord(keys)
        return False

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
            if ext == ".sh":
                cmd = ["bash", str(path)]
            elif ext == ".py":
                cmd = [sys.executable, str(path)]
            else:
                cmd = [str(path)]
            subprocess.Popen(cmd, cwd=str(path.parent), start_new_session=True)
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
                return self._lock_screen()

            if mtype == "screenshot":
                return self._trigger_screenshot()

            if mtype == "switch_window":
                if allow_hid:
                    return MacroResult(True, "ALT+TAB", hid_chord=keys_to_hid_chord(["alt", "tab"]))
                ok = self._send_keys(["alt", "tab"])
                return MacroResult(ok, "ALT+TAB" if ok else "KEY ERR")

            if mtype == "desktop_prev":
                if allow_hid:
                    return MacroResult(True, "DESK <", hid_chord=keys_to_hid_chord(["ctrl", "alt", "left"]))
                ok = self._send_keys(["ctrl", "alt", "left"])
                return MacroResult(ok, "DESK <" if ok else "KEY ERR")

            if mtype == "desktop_next":
                if allow_hid:
                    return MacroResult(True, "DESK >", hid_chord=keys_to_hid_chord(["ctrl", "alt", "right"]))
                ok = self._send_keys(["ctrl", "alt", "right"])
                return MacroResult(ok, "DESK >" if ok else "KEY ERR")

            if mtype == "hotkey":
                keys = entry_copy.get("keys", [])
                if not isinstance(keys, list) or not keys:
                    return MacroResult(False, "BAD KEYS")
                str_keys = [str(k) for k in keys]
                if allow_hid:
                    chord = keys_to_hid_chord(str_keys)
                    if chord is None:
                        return MacroResult(False, "BAD KEYS")
                    return MacroResult(True, "HOTKEY OK", hid_chord=chord)
                ok = self._send_keys(str_keys)
                return MacroResult(ok, "HOTKEY OK" if ok else "KEY ERR")

            if mtype == "open_app":
                if not target:
                    return MacroResult(False, "NO TARGET")
                if not shutil.which(target) and not Path(target).exists():
                    logger.warning("Configured Linux app not found: %s", target)
                    return MacroResult(False, "NOT FOUND")
                args = entry_copy.get("args", [])
                cmd = [target] + ([str(a) for a in args] if isinstance(args, list) else [])
                subprocess.Popen(cmd, shell=False, start_new_session=True)
                return MacroResult(True, "LAUNCHED")

            if mtype == "open_url":
                if not target:
                    return MacroResult(False, "NO URL")
                low = target.lower()
                if low.startswith(("http://", "https://")):
                    opener = shutil.which("xdg-open")
                    if not opener:
                        return MacroResult(False, "NO OPENER")
                    subprocess.Popen([opener, target], shell=False, start_new_session=True)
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
