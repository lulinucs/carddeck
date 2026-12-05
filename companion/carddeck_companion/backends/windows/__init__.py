"""Windows platform backend (pycaw + SMTC; Phase 4 adds Windows macros & telemetry)."""

from __future__ import annotations

from pathlib import Path

from ..base import AudioBackend, FavoritesStore, MediaBackend, PlatformBackend, PlatformCapabilities
from .audio import WindowsAudioBackend
from .media import WindowsMediaBackend


class WindowsBackend(PlatformBackend):
    def __init__(self, config_dir: Path) -> None:
        super().__init__()
        favorites = FavoritesStore(config_dir / "mixer_favorites.json")
        self._audio = WindowsAudioBackend(favorites)
        self._media = WindowsMediaBackend()
        self._caps = PlatformCapabilities(
            os_name="windows",
            display_server="win32",
            audio_mixer=True,
            media_info=self._media.available,
            macros=False,      # Planned: Phase 4
            telemetry=False,   # Planned: Phase 4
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
