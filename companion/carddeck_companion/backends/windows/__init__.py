"""Windows platform backend (pycaw + SMTC + Win32 macros + psutil/NVIDIA telemetry)."""

from __future__ import annotations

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
from .audio import WindowsAudioBackend
from .macros import WindowsMacroBackend
from .media import WindowsMediaBackend
from .telemetry import WindowsTelemetryBackend


class WindowsBackend(PlatformBackend):
    def __init__(self, config_dir: Path) -> None:
        super().__init__()
        favorites = FavoritesStore(config_dir / "mixer_favorites.json")
        self._audio = WindowsAudioBackend(favorites)
        self._media = WindowsMediaBackend()
        self._macros = WindowsMacroBackend(config_dir)
        self._telemetry = WindowsTelemetryBackend()
        self._caps = PlatformCapabilities(
            os_name="windows",
            display_server="win32",
            audio_mixer=True,
            media_info=self._media.available,
            macros=True,
            telemetry=True,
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

    @property
    def macros(self) -> MacroBackend:
        return self._macros

    @property
    def telemetry(self) -> TelemetryBackend:
        return self._telemetry

    def close(self) -> None:
        super().close()
        self._telemetry.close()
