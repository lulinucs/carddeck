"""Windows audio master + per-application session mixer via pycaw (thread-safe & low-latency)."""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, List, Tuple

import comtypes
from comtypes import COMError
from pycaw.pycaw import AudioUtilities

from ..base import AudioBackend, FavoritesStore

logger = logging.getLogger("carddeck.windows.audio")

_PRETTY_NAMES = {
    "firefox.exe": "Firefox",
    "chrome.exe": "Chrome",
    "msedge.exe": "Edge",
    "brave.exe": "Brave",
    "opera.exe": "Opera",
    "spotify.exe": "Spotify",
    "discord.exe": "Discord",
    "vlc.exe": "VLC",
    "obs64.exe": "OBS",
    "steamwebhelper.exe": "Steam",
    "code.exe": "VS Code",
    "teams.exe": "Teams",
    "ms-teams.exe": "Teams",
    "whatsapp.exe": "WhatsApp",
    "telegram.exe": "Telegram",
    "system": "System",
}


def _pretty_app_name(app_id: str) -> str:
    low = app_id.lower()
    if low in _PRETTY_NAMES:
        return _PRETTY_NAMES[low]
    stem = app_id[:-4] if low.endswith(".exe") else app_id
    stem = stem.replace("_", " ").replace("-", " ").strip()
    if not stem:
        return "App"
    return stem[0].upper() + stem[1:]


class WindowsAudioBackend(AudioBackend):
    """Controls Windows master volume and dynamic per-app audio sessions via pycaw.

    Thread-safe: COM is initialized per calling thread (thread-local), and operations
    are serialized with a fast local lock so HTTP commands and background polling never collide.
    """

    def __init__(self, favorites: FavoritesStore) -> None:
        self._favorites = favorites
        self._lock = threading.RLock()
        self._tls = threading.local()
        self._pid_name_cache: Dict[int, Tuple[str, float]] = {}

    def _ensure_com(self) -> None:
        if not getattr(self._tls, "com_init", False):
            try:
                comtypes.CoInitialize()
            except Exception:
                pass
            self._tls.com_init = True

    def _get_endpoint(self) -> Any:
        self._ensure_com()
        ep = getattr(self._tls, "endpoint", None)
        if ep is not None:
            return ep
        try:
            speakers = AudioUtilities.GetSpeakers()
            if speakers is not None and hasattr(speakers, "EndpointVolume"):
                self._tls.endpoint = speakers.EndpointVolume
                return self._tls.endpoint
        except Exception as exc:
            logger.warning("Failed to acquire Windows audio endpoint: %s", exc)
        self._tls.endpoint = None
        return None

    def _reset_endpoint(self) -> None:
        self._tls.endpoint = None

    def initialize(self) -> None:
        with self._lock:
            self._get_endpoint()

    def get_master_state(self) -> Tuple[int, bool]:
        with self._lock:
            ep = self._get_endpoint()
            if ep is None:
                return (-1, False)
            try:
                vol = int(round(ep.GetMasterVolumeLevelScalar() * 100.0))
                mute = bool(ep.GetMute())
                return (max(0, min(100, vol)), mute)
            except COMError:
                self._reset_endpoint()
                return (-1, False)
            except Exception as exc:
                logger.warning("Error reading master volume: %s", exc)
                return (-1, False)

    def adjust_master_volume(self, delta: int) -> None:
        with self._lock:
            cur_vol, _ = self.get_master_state()
            ep = self._get_endpoint()
            if cur_vol < 0 or ep is None:
                return
            target = max(0, min(100, cur_vol + int(delta)))
            try:
                ep.SetMasterVolumeLevelScalar(target / 100.0, None)
            except Exception as exc:
                logger.warning("Error setting master volume: %s", exc)
                self._reset_endpoint()

    def set_master_volume(self, level: int) -> None:
        with self._lock:
            ep = self._get_endpoint()
            if ep is None:
                return
            target = max(0, min(100, int(level)))
            try:
                ep.SetMasterVolumeLevelScalar(target / 100.0, None)
            except Exception as exc:
                logger.warning("Error setting absolute master volume: %s", exc)
                self._reset_endpoint()

    def toggle_master_mute(self) -> None:
        with self._lock:
            _, cur_mute = self.get_master_state()
            ep = self._get_endpoint()
            if ep is None:
                return
            try:
                ep.SetMute(0 if cur_mute else 1, None)
            except Exception as exc:
                logger.warning("Error toggling master mute: %s", exc)
                self._reset_endpoint()

    def _resolve_session_app_id(self, session: Any, now: float) -> str:
        pid = getattr(session, "ProcessId", None)
        if pid is not None and pid > 0:
            cached = self._pid_name_cache.get(pid)
            if cached is not None and (now - cached[1]) < 30.0:
                return cached[0]
        if session.Process is not None:
            proc_name = session.Process.name()
            if not proc_name:
                return ""
            app_id = proc_name.lower()
            if pid is not None and pid > 0:
                self._pid_name_cache[pid] = (app_id, now)
            return app_id
        return "system"

    def _iter_sessions(self) -> List[Tuple[str, Any]]:
        self._ensure_com()
        results: List[Tuple[str, Any]] = []
        now = time.monotonic()
        try:
            sessions = AudioUtilities.GetAllSessions()
        except Exception as exc:
            logger.warning("Failed to list Windows audio sessions: %s", exc)
            return results

        for session in sessions:
            try:
                sav = session.SimpleAudioVolume
                if sav is None:
                    continue
                app_id = self._resolve_session_app_id(session, now)
                if not app_id:
                    continue
                results.append((app_id, sav))
            except Exception:
                continue

        # Prune stale PID cache entries occasionally
        if len(self._pid_name_cache) > 128:
            self._pid_name_cache = {
                k: v for k, v in self._pid_name_cache.items() if (now - v[1]) < 30.0
            }
        return results

    def list_apps(self) -> List[Dict[str, Any]]:
        with self._lock:
            grouped: Dict[str, Dict[str, Any]] = {}
            for app_id, sav in self._iter_sessions():
                try:
                    vol = int(round(sav.GetMasterVolume() * 100.0))
                    mute = bool(sav.GetMute())
                except Exception:
                    continue

                vol = max(0, min(100, vol))
                if app_id not in grouped:
                    grouped[app_id] = {
                        "id": app_id,
                        "name": _pretty_app_name(app_id),
                        "vol": vol,
                        "mute": mute,
                        "pin": self._favorites.is_pinned(app_id),
                    }
                else:
                    grouped[app_id]["vol"] = max(grouped[app_id]["vol"], vol)
                    grouped[app_id]["mute"] = grouped[app_id]["mute"] and mute

            apps = list(grouped.values())
            apps.sort(key=lambda a: (0 if a["pin"] else (2 if a["id"] == "system" else 1), a["name"].lower()))
            return apps

    def adjust_app_volume(self, app_id: str, delta: int) -> None:
        target_id = app_id.strip().lower()
        if not target_id:
            return
        with self._lock:
            matching = [sav for aid, sav in self._iter_sessions() if aid == target_id]
            if not matching:
                return
            try:
                base_vol = max(int(round(sav.GetMasterVolume() * 100.0)) for sav in matching)
                next_vol = max(0, min(100, base_vol + int(delta)))
                scalar = next_vol / 100.0
                for sav in matching:
                    sav.SetMasterVolume(scalar, None)
            except Exception as exc:
                logger.warning("Error setting volume for %s: %s", target_id, exc)

    def set_app_volume(self, app_id: str, level: int) -> None:
        target_id = app_id.strip().lower()
        if not target_id:
            return
        with self._lock:
            matching = [sav for aid, sav in self._iter_sessions() if aid == target_id]
            if not matching:
                return
            try:
                next_vol = max(0, min(100, int(level)))
                scalar = next_vol / 100.0
                for sav in matching:
                    sav.SetMasterVolume(scalar, None)
            except Exception as exc:
                logger.warning("Error setting absolute volume for %s: %s", target_id, exc)

    def toggle_app_mute(self, app_id: str) -> None:
        target_id = app_id.strip().lower()
        if not target_id:
            return
        with self._lock:
            matching = [sav for aid, sav in self._iter_sessions() if aid == target_id]
            if not matching:
                return
            try:
                currently_muted = all(bool(sav.GetMute()) for sav in matching)
                next_mute = 0 if currently_muted else 1
                for sav in matching:
                    sav.SetMute(next_mute, None)
            except Exception as exc:
                logger.warning("Error toggling mute for %s: %s", target_id, exc)

    def toggle_app_pin(self, app_id: str) -> bool:
        with self._lock:
            return self._favorites.toggle(app_id)
