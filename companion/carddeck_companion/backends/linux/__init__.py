"""Linux platform backend scaffold (Pop!_OS 24.04 / Wayland & X11).

Planned implementation (dedicated Linux backend milestone):
- Audio: PipeWire / PulseAudio (`wpctl` / `pactl` / `pulsectl`)
- Media: MPRIS2 over D-Bus (`org.mpris.MediaPlayer2.*`)
- Telemetry: `psutil`, `lm-sensors`, NVIDIA (`nvidia-smi`) / AMD (`sysfs`/`rocm-smi`)
- Macros & Window Control: Wayland-safe defaults (xdg-open, COSMIC/GNOME/wl-clipboard/ydotool/wtype
  or HID fallback) + X11 support (`xdotool`/`wmctrl`) respecting session boundaries.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Tuple

from ..base import (
    EMPTY_MEDIA,
    AudioBackend,
    FavoritesStore,
    MediaBackend,
    PlatformBackend,
    PlatformCapabilities,
)

logger = logging.getLogger("carddeck.linux")


def detect_linux_display_server() -> str:
    session_type = os.environ.get("XDG_SESSION_TYPE", "").strip().lower()
    if session_type in ("wayland", "x11"):
        return session_type
    if os.environ.get("WAYLAND_DISPLAY"):
        return "wayland"
    if os.environ.get("DISPLAY"):
        return "x11"
    return "unknown"


class _StubLinuxAudioBackend(AudioBackend):
    """Placeholder until PipeWire/PulseAudio backend is implemented (never fakes values)."""

    def __init__(self, favorites: FavoritesStore) -> None:
        self._favorites = favorites

    def initialize(self) -> None:
        logger.warning(
            "Linux audio backend (PipeWire/PulseAudio) is not implemented yet; "
            "reporting unavailable master/session values."
        )

    def get_master_state(self) -> Tuple[int, bool]:
        return (-1, False)

    def adjust_master_volume(self, delta: int) -> None:
        (void_delta,) = (delta,)
        return

    def toggle_master_mute(self) -> None:
        return

    def list_apps(self) -> List[Dict[str, Any]]:
        return []

    def adjust_app_volume(self, app_id: str, delta: int) -> None:
        return

    def toggle_app_mute(self, app_id: str) -> None:
        return

    def toggle_app_pin(self, app_id: str) -> bool:
        return self._favorites.toggle(app_id)


class _StubLinuxMediaBackend(MediaBackend):
    """Placeholder until MPRIS D-Bus backend is implemented (never fakes metadata)."""

    def poll(self) -> Dict[str, str]:
        return dict(EMPTY_MEDIA)


class LinuxBackend(PlatformBackend):
    def __init__(self, config_dir: Path) -> None:
        super().__init__()
        favorites = FavoritesStore(config_dir / "mixer_favorites.json")
        self._audio = _StubLinuxAudioBackend(favorites)
        self._media = _StubLinuxMediaBackend()
        self._caps = PlatformCapabilities(
            os_name="linux",
            display_server=detect_linux_display_server(),
            audio_mixer=False,  # Planned: PipeWire/PulseAudio
            media_info=False,   # Planned: MPRIS D-Bus
            macros=False,       # Planned: Wayland/X11-aware actions
            telemetry=False,    # Planned: psutil + lm-sensors + GPU tools
        )

    @property
    def capabilities(self) -> PlatformCapabilities:
        return self._caps

    @property
    def audio(self) -> AudioBackend:
        return self._audio

    @property
    def media(self) -> MediaBackend:
        return self._media
