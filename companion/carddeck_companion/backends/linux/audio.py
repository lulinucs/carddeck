"""Linux PipeWire/PulseAudio master + per-application mixer backend.

Primary path: `pulsectl` (direct ctypes bindings to `libpulse.so.0` — zero subprocess
overhead, locale-independent, works natively on PipeWire via `pipewire-pulse`).
Fallback path: `LC_ALL=C pactl` CLI if `pulsectl` is not installed.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import threading
from typing import Any, Dict, List, Optional, Tuple

from ..base import AudioBackend, FavoritesStore

logger = logging.getLogger("carddeck.linux.audio")

try:
    import pulsectl  # type: ignore

    _PULSECTL_AVAILABLE = True
except Exception:
    pulsectl = None  # type: ignore
    _PULSECTL_AVAILABLE = False

_PRETTY_NAMES: Dict[str, str] = {
    "firefox": "Firefox",
    "firefox-esr": "Firefox",
    "firefox-bin": "Firefox",
    "chrome": "Chrome",
    "google-chrome": "Chrome",
    "chromium": "Chromium",
    "chromium-browser": "Chromium",
    "brave": "Brave",
    "brave-browser": "Brave",
    "microsoft-edge": "Edge",
    "opera": "Opera",
    "vivaldi-bin": "Vivaldi",
    "spotify": "Spotify",
    "discord": "Discord",
    "vesktop": "Discord",
    "vlc": "VLC",
    "mpv": "mpv",
    "obs": "OBS",
    "steam": "Steam",
    "steamwebhelper": "Steam",
    "code": "VS Code",
    "telegram-desktop": "Telegram",
    "rhythmbox": "Rhythmbox",
    "amberol": "Amberol",
    "celluloid": "Celluloid",
    "audacity": "Audacity",
    "system": "System",
}

_PCT_RE = re.compile(r"(\d+)%")


def _normalize_app_id(proplist: Dict[str, Any], fallback_name: str = "") -> str:
    raw = (
        proplist.get("application.process.binary")
        or proplist.get("application.name")
        or proplist.get("node.name")
        or proplist.get("media.name")
        or fallback_name
        or ""
    )
    text = str(raw).strip()
    if not text:
        return ""
    if "/" in text:
        text = text.rsplit("/", 1)[-1]
    low = text.lower()
    if low in ("speech-dispatcher-dummy", "speech-dispatcher"):
        return ""
    # Normalize common browser/electron wrappers
    if low.startswith("google-chrome"):
        return "chrome"
    if low.startswith("firefox"):
        return "firefox"
    if low.startswith("chromium"):
        return "chromium"
    if low.startswith("brave"):
        return "brave"
    if low.startswith("spotify"):
        return "spotify"
    if low.startswith("discord") or low == "vesktop":
        return "discord"
    return low[:48]


def _pretty_app_name(app_id: str, proplist: Optional[Dict[str, Any]] = None) -> str:
    low = app_id.lower()
    if low in _PRETTY_NAMES:
        return _PRETTY_NAMES[low]
    if proplist:
        app_name = str(proplist.get("application.name", "") or "").strip()
        if app_name and len(app_name) <= 24:
            return app_name
    stem = app_id.replace("_", " ").replace("-", " ").strip()
    if not stem:
        return "App"
    return stem[0].upper() + stem[1:]


class LinuxAudioBackend(AudioBackend):
    """Thread-safe PipeWire/PulseAudio mixer via pulsectl with pactl fallback."""

    def __init__(self, favorites: FavoritesStore) -> None:
        self._favorites = favorites
        self._lock = threading.RLock()
        self._pulse: Any = None
        self._pactl = shutil.which("pactl")
        self._available = False

    @property
    def available(self) -> bool:
        return self._available

    def _c_env(self) -> Dict[str, str]:
        env = dict(os.environ)
        env["LC_ALL"] = "C"
        env["LANG"] = "C"
        return env

    def _ensure_pulse(self) -> Any:
        if not _PULSECTL_AVAILABLE:
            return None
        if self._pulse is not None:
            return self._pulse
        try:
            self._pulse = pulsectl.Pulse("carddeck-companion")
            return self._pulse
        except Exception as exc:
            logger.debug("Could not connect to PulseAudio/PipeWire via pulsectl: %s", exc)
            self._pulse = None
            return None

    def _reset_pulse(self) -> None:
        if self._pulse is not None:
            try:
                self._pulse.close()
            except Exception:
                pass
            self._pulse = None

    def initialize(self) -> None:
        with self._lock:
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    info = pulse.server_info()
                    self._available = bool(info and info.default_sink_name)
                    if self._available:
                        logger.info(
                            "Linux audio backend ready via pulsectl (%s)",
                            getattr(info, "server_name", "PulseAudio/PipeWire"),
                        )
                        return
                except Exception as exc:
                    logger.debug("pulsectl probe failed: %s", exc)
                    self._reset_pulse()

            if self._pactl:
                vol, _ = self._pactl_get_master_state()
                if vol >= 0:
                    self._available = True
                    logger.info("Linux audio backend ready via pactl fallback.")
                    return

            self._available = False
            logger.warning("Linux audio backend unavailable (neither pulsectl nor pactl connected).")

    def close(self) -> None:
        with self._lock:
            self._reset_pulse()

    # ------------------------------------------------------------------
    # pulsectl helpers
    # ------------------------------------------------------------------

    def _get_default_sink(self, pulse: Any) -> Any:
        info = pulse.server_info()
        sink_name = getattr(info, "default_sink_name", None)
        if not sink_name:
            return None
        return pulse.get_sink_by_name(sink_name)

    def _get_default_source(self, pulse: Any) -> Any:
        info = pulse.server_info()
        source_name = getattr(info, "default_source_name", None)
        if not source_name:
            return None
        return pulse.get_source_by_name(source_name)

    # ------------------------------------------------------------------
    # pactl fallback helpers (LC_ALL=C)
    # ------------------------------------------------------------------

    def _run_pactl(self, args: List[str], timeout: float = 1.5) -> Optional[str]:
        if not self._pactl:
            return None
        try:
            res = subprocess.run(
                [self._pactl, *args],
                capture_output=True,
                text=True,
                timeout=timeout,
                env=self._c_env(),
            )
            if res.returncode == 0:
                return res.stdout
        except Exception as exc:
            logger.debug("pactl %s failed: %s", " ".join(args), exc)
        return None

    def _pactl_get_master_state(self) -> Tuple[int, bool]:
        out_vol = self._run_pactl(["get-sink-volume", "@DEFAULT_SINK@"])
        out_mute = self._run_pactl(["get-sink-mute", "@DEFAULT_SINK@"])
        if not out_vol:
            return (-1, False)
        matches = _PCT_RE.findall(out_vol)
        if not matches:
            return (-1, False)
        vol = max(0, min(100, int(round(sum(int(m) for m in matches) / len(matches)))))
        mute = bool(out_mute and "yes" in out_mute.lower())
        return (vol, mute)

    def _pactl_list_sink_inputs(self) -> List[Dict[str, Any]]:
        out = self._run_pactl(["-f", "json", "list", "sink-inputs"])
        if not out:
            return []
        try:
            parsed = json.loads(out)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []

    # ------------------------------------------------------------------
    # AudioBackend interface
    # ------------------------------------------------------------------

    def get_master_state(self) -> Tuple[int, bool]:
        with self._lock:
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    sink = self._get_default_sink(pulse)
                    if sink is not None:
                        vol = int(round(float(pulse.volume_get_all_chans(sink)) * 100.0))
                        mute = bool(sink.mute)
                        self._available = True
                        return (max(0, min(100, vol)), mute)
                except Exception as exc:
                    logger.debug("pulsectl get_master_state error: %s", exc)
                    self._reset_pulse()

            vol, mute = self._pactl_get_master_state()
            if vol >= 0:
                self._available = True
            return (vol, mute)

    def adjust_master_volume(self, delta: int) -> None:
        with self._lock:
            cur_vol, _ = self.get_master_state()
            if cur_vol < 0:
                return
            target = max(0, min(100, cur_vol + int(delta)))
            self.set_master_volume(target)

    def set_master_volume(self, level: int) -> None:
        target = max(0, min(100, int(level)))
        with self._lock:
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    sink = self._get_default_sink(pulse)
                    if sink is not None:
                        pulse.volume_set_all_chans(sink, target / 100.0)
                        return
                except Exception as exc:
                    logger.debug("pulsectl set_master_volume error: %s", exc)
                    self._reset_pulse()

            self._run_pactl(["set-sink-volume", "@DEFAULT_SINK@", f"{target}%"])

    def toggle_master_mute(self) -> None:
        with self._lock:
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    sink = self._get_default_sink(pulse)
                    if sink is not None:
                        pulse.mute(sink, not bool(sink.mute))
                        return
                except Exception as exc:
                    logger.debug("pulsectl toggle_master_mute error: %s", exc)
                    self._reset_pulse()

            self._run_pactl(["set-sink-mute", "@DEFAULT_SINK@", "toggle"])

    def toggle_mic_mute(self) -> Tuple[bool, Optional[bool]]:
        """Toggle default microphone mute. Returns (ok, is_now_muted)."""
        with self._lock:
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    src = self._get_default_source(pulse)
                    if src is not None:
                        nxt = not bool(src.mute)
                        pulse.mute(src, nxt)
                        return (True, nxt)
                except Exception as exc:
                    logger.debug("pulsectl toggle_mic_mute error: %s", exc)
                    self._reset_pulse()

            if self._run_pactl(["set-source-mute", "@DEFAULT_SOURCE@", "toggle"]) is not None:
                out = self._run_pactl(["get-source-mute", "@DEFAULT_SOURCE@"])
                if out:
                    return (True, "yes" in out.lower())
                return (True, None)
            return (False, None)

    def list_apps(self) -> List[Dict[str, Any]]:
        with self._lock:
            grouped: Dict[str, Dict[str, Any]] = {}
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    for si in pulse.sink_input_list():
                        proplist = dict(getattr(si, "proplist", {}) or {})
                        app_id = _normalize_app_id(proplist, getattr(si, "name", "") or "")
                        if not app_id:
                            continue
                        vol = max(0, min(100, int(round(float(pulse.volume_get_all_chans(si)) * 100.0))))
                        mute = bool(si.mute)
                        if app_id not in grouped:
                            grouped[app_id] = {
                                "id": app_id,
                                "name": _pretty_app_name(app_id, proplist),
                                "vol": vol,
                                "mute": mute,
                                "pin": self._favorites.is_pinned(app_id),
                            }
                        else:
                            grouped[app_id]["vol"] = max(grouped[app_id]["vol"], vol)
                            grouped[app_id]["mute"] = grouped[app_id]["mute"] and mute
                    apps = list(grouped.values())
                    apps.sort(key=lambda a: (0 if a["pin"] else 1, a["name"].lower()))
                    return apps
                except Exception as exc:
                    logger.debug("pulsectl list_apps error: %s", exc)
                    self._reset_pulse()

            # pactl JSON fallback
            for si in self._pactl_list_sink_inputs():
                proplist = si.get("properties") or {}
                app_id = _normalize_app_id(proplist, str(si.get("name", "")))
                if not app_id:
                    continue
                vol_obj = si.get("volume") or {}
                pcts: List[int] = []
                for ch in vol_obj.values():
                    if isinstance(ch, dict):
                        m = _PCT_RE.search(str(ch.get("value_percent", "")))
                        if m:
                            pcts.append(int(m.group(1)))
                vol = max(0, min(100, int(round(sum(pcts) / len(pcts))))) if pcts else 100
                mute = bool(si.get("mute", False))
                if app_id not in grouped:
                    grouped[app_id] = {
                        "id": app_id,
                        "name": _pretty_app_name(app_id, proplist),
                        "vol": vol,
                        "mute": mute,
                        "pin": self._favorites.is_pinned(app_id),
                    }
                else:
                    grouped[app_id]["vol"] = max(grouped[app_id]["vol"], vol)
                    grouped[app_id]["mute"] = grouped[app_id]["mute"] and mute

            apps = list(grouped.values())
            apps.sort(key=lambda a: (0 if a["pin"] else 1, a["name"].lower()))
            return apps

    def _matching_pulse_inputs(self, pulse: Any, target_id: str) -> List[Any]:
        matches: List[Any] = []
        for si in pulse.sink_input_list():
            proplist = dict(getattr(si, "proplist", {}) or {})
            aid = _normalize_app_id(proplist, getattr(si, "name", "") or "")
            if aid == target_id:
                matches.append(si)
        return matches

    def adjust_app_volume(self, app_id: str, delta: int) -> None:
        target_id = app_id.strip().lower()
        if not target_id:
            return
        with self._lock:
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    matches = self._matching_pulse_inputs(pulse, target_id)
                    if not matches:
                        return
                    base_vol = max(
                        int(round(float(pulse.volume_get_all_chans(si)) * 100.0)) for si in matches
                    )
                    next_vol = max(0, min(100, base_vol + int(delta)))
                    scalar = next_vol / 100.0
                    for si in matches:
                        pulse.volume_set_all_chans(si, scalar)
                    return
                except Exception as exc:
                    logger.debug("pulsectl adjust_app_volume error: %s", exc)
                    self._reset_pulse()

            for app in self.list_apps():
                if app["id"] == target_id:
                    self.set_app_volume(target_id, int(app["vol"]) + int(delta))
                    return

    def set_app_volume(self, app_id: str, level: int) -> None:
        target_id = app_id.strip().lower()
        if not target_id:
            return
        next_vol = max(0, min(100, int(level)))
        with self._lock:
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    matches = self._matching_pulse_inputs(pulse, target_id)
                    if not matches:
                        return
                    scalar = next_vol / 100.0
                    for si in matches:
                        pulse.volume_set_all_chans(si, scalar)
                    return
                except Exception as exc:
                    logger.debug("pulsectl set_app_volume error: %s", exc)
                    self._reset_pulse()

            for si in self._pactl_list_sink_inputs():
                proplist = si.get("properties") or {}
                if _normalize_app_id(proplist, str(si.get("name", ""))) == target_id:
                    idx = si.get("index")
                    if idx is not None:
                        self._run_pactl(["set-sink-input-volume", str(idx), f"{next_vol}%"])

    def toggle_app_mute(self, app_id: str) -> None:
        target_id = app_id.strip().lower()
        if not target_id:
            return
        with self._lock:
            pulse = self._ensure_pulse()
            if pulse is not None:
                try:
                    matches = self._matching_pulse_inputs(pulse, target_id)
                    if not matches:
                        return
                    currently_muted = all(bool(si.mute) for si in matches)
                    next_mute = not currently_muted
                    for si in matches:
                        pulse.mute(si, next_mute)
                    return
                except Exception as exc:
                    logger.debug("pulsectl toggle_app_mute error: %s", exc)
                    self._reset_pulse()

            matching_indices: List[Tuple[int, bool]] = []
            for si in self._pactl_list_sink_inputs():
                proplist = si.get("properties") or {}
                if _normalize_app_id(proplist, str(si.get("name", ""))) == target_id:
                    idx = si.get("index")
                    if idx is not None:
                        matching_indices.append((int(idx), bool(si.get("mute", False))))
            if not matching_indices:
                return
            next_val = "0" if all(m for _, m in matching_indices) else "1"
            for idx, _ in matching_indices:
                self._run_pactl(["set-sink-input-mute", str(idx), next_val])

    def toggle_app_pin(self, app_id: str) -> bool:
        with self._lock:
            return self._favorites.toggle(app_id)
