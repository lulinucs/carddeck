"""Windows Global System Media Transport Controls (SMTC) Now Playing backend."""

from __future__ import annotations

import asyncio
import logging
from typing import Dict

from ..base import EMPTY_MEDIA, MediaBackend

logger = logging.getLogger("carddeck.windows.media")

try:
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
    )

    _WINRT_AVAILABLE = True
except Exception:
    _WINRT_AVAILABLE = False


def _normalize_source_app(aumid: str) -> str:
    if not aumid:
        return ""
    low = aumid.lower()
    if "spotify" in low:
        return "Spotify"
    if "firefox" in low or "308046b0af4a39cb" in low:
        return "Firefox"
    if "chrome" in low:
        return "Chrome"
    if "msedge" in low or "edge" in low:
        return "Edge"
    if "brave" in low:
        return "Brave"
    if "vlc" in low:
        return "VLC"
    if "music" in low or "zunemusic" in low:
        return "Media Player"
    if "!" in aumid:
        tail = aumid.split("!")[-1]
        if tail:
            return tail[:14]
    if low.endswith(".exe"):
        return aumid[:-4][:14]
    return aumid[:14]


class WindowsMediaBackend(MediaBackend):
    """Polls Windows SMTC for real track/artist/app/playback status when available."""

    def __init__(self) -> None:
        self._available = _WINRT_AVAILABLE
        self._loop: asyncio.AbstractEventLoop | None = None
        self._manager = None
        if self._available:
            self._loop = asyncio.new_event_loop()

    @property
    def available(self) -> bool:
        return self._available

    def close(self) -> None:
        if self._loop is not None:
            try:
                self._loop.close()
            except Exception:
                pass
            self._loop = None

    async def _poll_async(self) -> Dict[str, str]:
        if self._manager is None:
            self._manager = await SessionManager.request_async()
        if self._manager is None:
            return dict(EMPTY_MEDIA)

        session = self._manager.get_current_session()
        if session is None:
            return dict(EMPTY_MEDIA)

        playback_info = session.get_playback_info()
        status_enum = playback_info.playback_status if playback_info else None
        if status_enum == PlaybackStatus.PLAYING:
            st = "PLAY"
        elif status_enum == PlaybackStatus.PAUSED:
            st = "PAUSE"
        elif status_enum == PlaybackStatus.STOPPED:
            st = "STOP"
        else:
            st = "NONE"

        title = ""
        artist = ""
        try:
            props = await session.try_get_media_properties_async()
            if props is not None:
                title = (props.title or "").strip()
                artist = (props.artist or "").strip()
        except Exception:
            pass

        app = _normalize_source_app(session.source_app_user_model_id or "")
        return {"st": st, "title": title, "artist": artist, "app": app}

    def poll(self) -> Dict[str, str]:
        if not self._available or self._loop is None:
            return dict(EMPTY_MEDIA)
        try:
            return self._loop.run_until_complete(self._poll_async())
        except Exception as exc:
            logger.debug("SMTC poll skipped: %s", exc)
            self._manager = None
            return dict(EMPTY_MEDIA)
