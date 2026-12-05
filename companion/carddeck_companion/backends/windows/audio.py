"""Windows audio master + per-application session mixer via pycaw."""

from __future__ import annotations

import logging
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
    """Controls Windows master volume and dynamic per-app audio sessions via pycaw."""

    def __init__(self, favorites: FavoritesStore) -> None:
        self._favorites = favorites
        self._endpoint = None
        self._com_initialized = False

    def initialize(self) -> None:
        if not self._com_initialized:
            comtypes.CoInitialize()
            self._com_initialized = True
        self._refresh_endpoint()

    def _refresh_endpoint(self) -> None:
        try:
            speakers = AudioUtilities.GetSpeakers()
            if speakers is not None and hasattr(speakers, "EndpointVolume"):
                self._endpoint = speakers.EndpointVolume
            else:
                self._endpoint = None
        except Exception as exc:
            logger.warning("Failed to acquire Windows audio endpoint: %s", exc)
            self._endpoint = None

    def get_master_state(self) -> Tuple[int, bool]:
        if self._endpoint is None:
            self._refresh_endpoint()
        if self._endpoint is None:
            return (-1, False)
        try:
            vol = int(round(self._endpoint.GetMasterVolumeLevelScalar() * 100.0))
            mute = bool(self._endpoint.GetMute())
            return (max(0, min(100, vol)), mute)
        except COMError:
            self._refresh_endpoint()
            return (-1, False)
        except Exception as exc:
            logger.warning("Error reading master volume: %s", exc)
            return (-1, False)

    def adjust_master_volume(self, delta: int) -> None:
        cur_vol, _ = self.get_master_state()
        if cur_vol < 0 or self._endpoint is None:
            return
        target = max(0, min(100, cur_vol + int(delta)))
        try:
            self._endpoint.SetMasterVolumeLevelScalar(target / 100.0, None)
        except Exception as exc:
            logger.warning("Error setting master volume: %s", exc)
            self._refresh_endpoint()

    def toggle_master_mute(self) -> None:
        _, cur_mute = self.get_master_state()
        if self._endpoint is None:
            return
        try:
            self._endpoint.SetMute(0 if cur_mute else 1, None)
        except Exception as exc:
            logger.warning("Error toggling master mute: %s", exc)
            self._refresh_endpoint()

    def _iter_sessions(self) -> List[Tuple[str, Any]]:
        results: List[Tuple[str, Any]] = []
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
                if session.Process is not None:
                    proc_name = session.Process.name()
                    if not proc_name:
                        continue
                    app_id = proc_name.lower()
                else:
                    app_id = "system"
                results.append((app_id, sav))
            except Exception:
                continue
        return results

    def list_apps(self) -> List[Dict[str, Any]]:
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

    def toggle_app_mute(self, app_id: str) -> None:
        target_id = app_id.strip().lower()
        if not target_id:
            return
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
        return self._favorites.toggle(app_id)
