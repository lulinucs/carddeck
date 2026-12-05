"""Linux platform backend (Pop!_OS 24.04 / PipeWire, MPRIS2, hwmon/NVML, X11/Wayland)."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from ..base import (
    AudioBackend,
    FavoritesStore,
    MacroBackend,
    MediaBackend,
    PlatformBackend,
    PlatformCapabilities,
    TelemetryBackend,
)
from .audio import LinuxAudioBackend
from .macros import LinuxMacroBackend
from .media import LinuxMediaBackend
from .telemetry import LinuxTelemetryBackend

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


class LinuxBackend(PlatformBackend):
    def __init__(self, config_dir: Path) -> None:
        super().__init__()
        display_server = detect_linux_display_server()
        favorites = FavoritesStore(config_dir / "mixer_favorites.json")
        self._audio = LinuxAudioBackend(favorites)
        self._media = LinuxMediaBackend()
        self._macros = LinuxMacroBackend(config_dir, audio_backend=self._audio, display_server=display_server)
        self._telemetry = LinuxTelemetryBackend()
        self._display_server = display_server

    def initialize(self) -> None:
        self._audio.initialize()

    @property
    def capabilities(self) -> PlatformCapabilities:
        return PlatformCapabilities(
            os_name="linux",
            display_server=self._display_server,
            audio_mixer=self._audio.available or True,
            media_info=self._media.available,
            macros=True,
            telemetry=True,
        )

    @property
    def audio(self) -> AudioBackend:
        return self._audio

    @property
    def media(self) -> MediaBackend:
        return self._media

    @property
    def macros(self) -> MacroBackend:
        return self._macros

    @property
    def telemetry(self) -> TelemetryBackend:
        return self._telemetry

    def close(self) -> None:
        self._audio.close()
        self._media.close()
        self._macros.close()
        self._telemetry.close()
