"""OS-agnostic backend contracts for the CardDeck Companion service."""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger("carddeck.backend")

EMPTY_MEDIA: Dict[str, Any] = {
    "st": "NONE",
    "title": "",
    "artist": "",
    "album": "",
    "app": "",
    "pos": -1,
    "dur": -1,
    "tl_ts": 0,
    "timeline_valid": False,
    "can_seek": False,
    "rate": 1.0,
    "art_rev": 0,
}
MAX_MACRO_PAGES = 4
MAX_MACROS_PER_PAGE = 6
DISRUPTIVE_MACRO_TYPES = {"lock_screen", "shutdown", "reboot", "sleep"}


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


class MacroRegistry:
    """Loads and hot-reloads locally authorized macros from config/macros.json."""

    def __init__(self, path: Path, os_name: str) -> None:
        self._path = path
        self._os_name = os_name
        self._mtime: float = -1.0
        self._pages: List[Dict[str, Any]] = []
        self._by_id: Dict[str, Dict[str, Any]] = {}
        self.reload(force=True)

    @property
    def pages(self) -> List[Dict[str, Any]]:
        return self._pages

    def get(self, macro_id: str) -> Optional[Dict[str, Any]]:
        return self._by_id.get(macro_id)

    def resolve_target(self, entry: Dict[str, Any]) -> str:
        raw = entry.get("target", "")
        if isinstance(raw, dict):
            return str(raw.get(self._os_name, "")).strip()
        return str(raw).strip()

    def reload(self, force: bool = False) -> bool:
        """Reload macros.json if changed on disk. Returns True if definitions changed."""
        try:
            if not self._path.exists():
                if self._pages or force:
                    self._pages = []
                    self._by_id = {}
                    self._mtime = -1.0
                    return True
                return False

            mtime = self._path.stat().st_mtime
            if not force and mtime == self._mtime:
                return False

            data = json.loads(self._path.read_text(encoding="utf-8"))
            raw_pages = data.get("pages", [])
            if not isinstance(raw_pages, list):
                return False

            pages: List[Dict[str, Any]] = []
            by_id: Dict[str, Dict[str, Any]] = {}

            for p in raw_pages[:MAX_MACRO_PAGES]:
                if not isinstance(p, dict):
                    continue
                p_name = str(p.get("name", "PAGE")).strip() or "PAGE"
                raw_items = p.get("items", [])
                items: List[Dict[str, Any]] = []
                if isinstance(raw_items, list):
                    for item in raw_items[:MAX_MACROS_PER_PAGE]:
                        if not isinstance(item, dict):
                            continue
                        mid = str(item.get("id", "")).strip()
                        label = str(item.get("label", mid)).strip()
                        mtype = str(item.get("type", "")).strip().lower()
                        if not mid or not mtype:
                            continue
                        normalized = dict(item)
                        normalized["id"] = mid
                        normalized["label"] = label
                        normalized["type"] = mtype
                        if "confirm" in item:
                            normalized["confirm"] = bool(item["confirm"])
                        else:
                            normalized["confirm"] = mtype in DISRUPTIVE_MACRO_TYPES
                        items.append(normalized)
                        by_id[mid] = normalized
                pages.append({"name": p_name, "items": items})

            self._pages = pages
            self._by_id = by_id
            self._mtime = mtime
            logger.info("Loaded %d macro(s) across %d page(s) from %s", len(by_id), len(pages), self._path.name)
            return True
        except Exception as exc:
            logger.warning("Failed to load macros from %s: %s", self._path, exc)
            return False

    def export_protocol_pages(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": p["name"],
                "items": [{"id": it["id"], "lbl": it["label"]} for it in p["items"]],
            }
            for p in self._pages
        ]

    def export_rich_pages(self) -> List[Dict[str, Any]]:
        return [
            {
                "name": p["name"],
                "items": [
                    {
                        "id": it["id"],
                        "lbl": it["label"],
                        "type": it["type"],
                        "confirm": bool(it.get("confirm", False)),
                    }
                    for it in p["items"]
                ],
            }
            for p in self._pages
        ]


class AudioBackend(ABC):
    """Master and per-application audio control contract."""

    def initialize(self) -> None:
        """Optional thread/runtime setup."""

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

    def set_master_volume(self, level: int) -> None:
        """Set absolute master volume (0..100). Fallback uses relative delta."""
        cur, _ = self.get_master_state()
        if cur >= 0:
            target = max(0, min(100, int(level)))
            if target != cur:
                self.adjust_master_volume(target - cur)

    def set_app_volume(self, app_id: str, level: int) -> None:
        """Set absolute app volume (0..100). Fallback computes relative delta."""
        target = max(0, min(100, int(level)))
        for app in self.list_apps():
            if str(app.get("id", "")).lower() == app_id.strip().lower():
                cur = int(app.get("vol", target))
                if target != cur:
                    self.adjust_app_volume(app_id, target - cur)
                return


class MediaBackend(ABC):
    """Now Playing metadata and direct OS media transport contract (SMTC on Windows, MPRIS on Linux)."""

    def close(self) -> None:
        """Optional cleanup."""

    @abstractmethod
    def poll(self) -> Dict[str, Any]:
        """Return {'st', 'title', 'artist', 'album', 'app', 'pos', 'dur', 'art_rev'}."""

    def play_pause(self) -> bool:
        """Toggle play/pause directly via OS media API."""
        return False

    def next_track(self) -> bool:
        """Skip to next track directly via OS media API."""
        return False

    def prev_track(self) -> bool:
        """Skip to previous track directly via OS media API."""
        return False

    def seek_to(self, position_sec: float) -> bool:
        """Seek playback position (seconds) when supported by active session."""
        return False

    def get_artwork(self) -> Tuple[Optional[bytes], str, int]:
        """Return cached (image_bytes, mime_type, art_rev) or (None, '', 0)."""
        return (None, "", 0)


@dataclass(frozen=True)
class MacroResult:
    ok: bool
    message: str
    hid_chord: Optional[Tuple[int, int]] = None  # Optional (modifiers, hid_keycode) for hardware HID execution


class MacroBackend(ABC):
    """Authorized local macro execution contract."""

    def reload_if_changed(self) -> bool:
        return False

    def get_protocol_pages(self) -> List[Dict[str, Any]]:
        return []

    def get_rich_pages(self) -> List[Dict[str, Any]]:
        return self.get_protocol_pages()

    def execute(self, macro_id: str, allow_hid: bool = True) -> MacroResult:
        return MacroResult(False, "UNAVAILABLE")


class TelemetryBackend(ABC):
    """Host telemetry contract (psutil, lm-sensors, GPU tools)."""

    def poll(self) -> Optional[Dict[str, Any]]:
        return None


class MouseCaptureBackend(ABC):
    """Platform-specific physical mouse capture & global hotkey contract for Mouse Bridge."""

    @property
    def available(self) -> bool:
        return False

    @property
    def is_captured(self) -> bool:
        return False

    def start(
        self,
        on_toggle: Any,
        on_emergency_release: Any,
        on_move_delta: Any,
        on_button: Any,
    ) -> bool:
        """Start hotkey listener (without capturing mouse yet). Returns True if active."""
        return False

    def set_captured(self, captured: bool) -> bool:
        """Enable or release physical mouse capture cleanly."""
        return False

    def stop(self) -> None:
        """Release any capture and stop listeners."""


class RemoteInputBackend(ABC):
    """Platform-specific synthetic mouse/keyboard input contract for CardDeck Pocket Remote."""

    @property
    def available(self) -> bool:
        return False

    def move_relative(self, dx: int, dy: int) -> bool:
        return False

    def mouse_button(self, button: str, down: bool) -> bool:
        return False

    def mouse_click(self, button: str) -> bool:
        ok1 = self.mouse_button(button, True)
        ok2 = self.mouse_button(button, False)
        return ok1 and ok2

    def scroll(self, dx: int, dy: int) -> bool:
        return False

    def send_text(self, text: str) -> bool:
        return False

    def send_key(self, key_name: str, down: Optional[bool] = None) -> bool:
        return False

    def release_all(self) -> None:
        """Release any held synthetic mouse buttons or keyboard modifiers."""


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
