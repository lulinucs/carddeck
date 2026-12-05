"""OS-agnostic backend contracts for the CardDeck Companion service."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("carddeck.backend")

EMPTY_MEDIA: Dict[str, str] = {"st": "NONE", "title": "", "artist": "", "app": ""}


@dataclass(frozen=True)
class PlatformCapabilities:
    """Declares what the active OS backend currently supports (never fakes data)."""

    os_name: str
    display_server: str = "native"  # "win32", "wayland", "x11", "unknown"
    audio_mixer: bool = False
    media_info: bool = False
    macros: bool = False
    telemetry: bool = False


class FavoritesStore:
    """Shared persistence for pinned mixer applications (config/mixer_favorites.json)."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._pinned: Set[str] = set()
        self.load()

    @property
    def pinned(self) -> Set[str]:
        return self._pinned

    def is_pinned(self, app_id: str) -> bool:
        return app_id.strip().lower() in self._pinned

    def load(self) -> None:
        try:
            if self._path.exists():
                data = json.loads(self._path.read_text(encoding="utf-8"))
                raw = data.get("pinned_apps", [])
                if isinstance(raw, list):
                    self._pinned = {str(item).strip().lower() for item in raw if str(item).strip()}
        except Exception as exc:
            logger.warning("Could not read mixer favorites (%s): %s", self._path, exc)

    def save(self) -> None:
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = {"pinned_apps": sorted(self._pinned)}
            self._path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        except Exception as exc:
            logger.warning("Could not save mixer favorites (%s): %s", self._path, exc)

    def toggle(self, app_id: str) -> bool:
        key = app_id.strip().lower()
        if not key:
            return False
        if key in self._pinned:
            self._pinned.remove(key)
            pinned = False
        else:
            self._pinned.add(key)
            pinned = True
        self.save()
        return pinned


class AudioBackend(ABC):
    """Master and per-application audio control contract."""

    def initialize(self) -> None:
        """Optional thread/runtime setup (e.g. COM init on Windows, Pulse/PipeWire socket on Linux)."""

    def close(self) -> None:
        """Optional cleanup."""

    @abstractmethod
    def get_master_state(self) -> Tuple[int, bool]:
        """Return (volume_percent 0..100 or -1 if unavailable, muted)."""

    @abstractmethod
    def adjust_master_volume(self, delta: int) -> None:
        """Adjust master volume by signed percentage delta."""

    @abstractmethod
    def toggle_master_mute(self) -> None:
        """Toggle master mute state."""

    @abstractmethod
    def list_apps(self) -> List[Dict[str, Any]]:
        """Return active audio app sessions normalized to protocol v1 schema."""

    @abstractmethod
    def adjust_app_volume(self, app_id: str, delta: int) -> None:
        """Adjust volume for all active streams belonging to app_id."""

    @abstractmethod
    def toggle_app_mute(self, app_id: str) -> None:
        """Toggle mute for all active streams belonging to app_id."""

    @abstractmethod
    def toggle_app_pin(self, app_id: str) -> bool:
        """Pin or unpin app_id as a favorite."""


class MediaBackend(ABC):
    """Now Playing metadata contract (SMTC on Windows, MPRIS D-Bus on Linux)."""

    def close(self) -> None:
        """Optional cleanup."""

    @abstractmethod
    def poll(self) -> Dict[str, str]:
        """Return {'st': 'PLAY'|'PAUSE'|'STOP'|'NONE', 'title': ..., 'artist': ..., 'app': ...}."""


class MacroBackend(ABC):
    """Authorized local macro execution contract (Phase 4)."""

    def execute(self, macro_id: str) -> Tuple[bool, str]:
        return (False, "Macros backend not implemented yet")


class TelemetryBackend(ABC):
    """Host telemetry contract (Phase 4 — psutil, lm-sensors, GPU tools)."""

    def poll(self) -> Optional[Dict[str, Any]]:
        return None


class PlatformBackend(ABC):
    """Aggregates all OS-specific subsystems behind a uniform companion API."""

    @property
    @abstractmethod
    def capabilities(self) -> PlatformCapabilities:
        """Return declared capabilities for this platform."""

    @property
    @abstractmethod
    def audio(self) -> AudioBackend:
        """Return audio mixer backend."""

    @property
    @abstractmethod
    def media(self) -> MediaBackend:
        """Return media metadata backend."""

    @property
    def macros(self) -> MacroBackend:
        return self._default_macros

    @property
    def telemetry(self) -> TelemetryBackend:
        return self._default_telemetry

    def __init__(self) -> None:
        self._default_macros = MacroBackend()
        self._default_telemetry = TelemetryBackend()

    def initialize(self) -> None:
        self.audio.initialize()

    def close(self) -> None:
        self.audio.close()
        self.media.close()
