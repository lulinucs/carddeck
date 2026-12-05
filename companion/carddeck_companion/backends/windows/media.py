"""Windows Global System Media Transport Controls (SMTC) metadata + direct OS playback control."""

from __future__ import annotations

import asyncio
import ctypes
import logging
import threading
import time
from typing import Any, Dict, Optional, Tuple

from ..base import EMPTY_MEDIA, MediaBackend

logger = logging.getLogger("carddeck.windows.media")

_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_PLAY_PAUSE = 0xB3
_KEYEVENTF_EXTENDEDKEY = 0x0001
_KEYEVENTF_KEYUP = 0x0002
_MAX_ARTWORK_BYTES = 262144  # 256 KB safety cap for legacy Android WebView

try:
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
    )
    from winrt.windows.storage.streams import DataReader

    _WINRT_AVAILABLE = True
except Exception:
    _WINRT_AVAILABLE = False


def _send_media_vk(vk: int) -> bool:
    try:
        user32 = ctypes.windll.user32
        user32.keybd_event(vk, 0, _KEYEVENTF_EXTENDEDKEY, 0)
        time.sleep(0.01)
        user32.keybd_event(vk, 0, _KEYEVENTF_EXTENDEDKEY | _KEYEVENTF_KEYUP, 0)
        return True
    except Exception as exc:
        logger.warning("Media key fallback failed (vk=%#x): %s", vk, exc)
        return False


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
            return tail[:16]
    if low.endswith(".exe"):
        return aumid[:-4][:16]
    return aumid[:16]


def _detect_image_mime(data: bytes) -> str:
    if data.startswith(b"\x89PNG"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and b"WEBP" in data[:16]:
        return "image/webp"
    return "image/jpeg"


class WindowsMediaBackend(MediaBackend):
    """Polls Windows SMTC for metadata, progress, cached artwork, and direct OS media transport."""

    def __init__(self) -> None:
        self._available = _WINRT_AVAILABLE
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._manager = None
        if self._available:
            self._loop = asyncio.new_event_loop()

        self._art_key: Tuple[str, str, str] = ("", "", "")
        self._art_bytes: Optional[bytes] = None
        self._art_mime: str = ""
        self._art_rev: int = 0

    @property
    def available(self) -> bool:
        return self._available

    def close(self) -> None:
        with self._lock:
            if self._loop is not None:
                try:
                    self._loop.close()
                except Exception:
                    pass
                self._loop = None

    def get_artwork(self) -> Tuple[Optional[bytes], str, int]:
        with self._lock:
            return (self._art_bytes, self._art_mime, self._art_rev)

    async def _ensure_manager(self) -> Any:
        if self._manager is None:
            self._manager = await asyncio.wait_for(SessionManager.request_async(), timeout=1.5)
        return self._manager

    async def _fetch_thumbnail(self, thumb_ref: Any) -> Optional[bytes]:
        if thumb_ref is None:
            return None
        stream = None
        reader = None
        try:
            stream = await asyncio.wait_for(thumb_ref.open_read_async(), timeout=0.8)
            size = int(getattr(stream, "size", 0) or 0)
            if size <= 0 or size > _MAX_ARTWORK_BYTES:
                return None
            reader = DataReader(stream.get_input_stream_at(0))
            loaded = await asyncio.wait_for(reader.load_async(size), timeout=0.8)
            if loaded <= 0:
                return None
            out = bytearray(loaded)
            reader.read_bytes(out)
            return bytes(out)
        except Exception as exc:
            logger.debug("SMTC thumbnail read skipped: %s", exc)
            return None
        finally:
            try:
                if reader is not None:
                    reader.close()
            except Exception:
                pass
            try:
                if stream is not None:
                    stream.close()
            except Exception:
                pass

    async def _poll_async(self) -> Dict[str, Any]:
        mgr = await self._ensure_manager()
        if mgr is None:
            return dict(EMPTY_MEDIA)

        session = mgr.get_current_session()
        if session is None:
            if self._art_bytes is not None:
                self._art_key = ("", "", "")
                self._art_bytes = None
                self._art_mime = ""
                self._art_rev += 1
            out = dict(EMPTY_MEDIA)
            out["art_rev"] = self._art_rev
            return out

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
        album = ""
        thumb_ref = None
        try:
            props = await asyncio.wait_for(session.try_get_media_properties_async(), timeout=1.0)
            if props is not None:
                title = (props.title or "").strip()
                artist = (props.artist or "").strip()
                album = (props.album_title or "").strip()
                thumb_ref = getattr(props, "thumbnail", None)
        except Exception:
            pass

        pos_s = -1
        dur_s = -1
        try:
            tl = session.get_timeline_properties()
            if tl is not None:
                end_val = tl.end_time.total_seconds() if tl.end_time is not None else 0.0
                pos_val = tl.position.total_seconds() if tl.position is not None else 0.0
                if end_val > 1.0:
                    dur_s = int(round(end_val))
                    pos_s = max(0, min(dur_s, int(round(pos_val))))
        except Exception:
            pass

        app = _normalize_source_app(session.source_app_user_model_id or "")

        # Refresh artwork ONLY when the active track changes
        art_key = (title, artist, app)
        if art_key != self._art_key:
            self._art_key = art_key
            raw_img = await self._fetch_thumbnail(thumb_ref) if (title or artist) else None
            if raw_img:
                self._art_bytes = raw_img
                self._art_mime = _detect_image_mime(raw_img)
            else:
                self._art_bytes = None
                self._art_mime = ""
            self._art_rev += 1

        return {
            "st": st,
            "title": title,
            "artist": artist,
            "album": album,
            "app": app,
            "pos": pos_s,
            "dur": dur_s,
            "art_rev": self._art_rev if self._art_bytes else 0,
        }

    def poll(self) -> Dict[str, Any]:
        if not self._available or self._loop is None:
            return dict(EMPTY_MEDIA)
        with self._lock:
            try:
                return self._loop.run_until_complete(self._poll_async())
            except Exception as exc:
                logger.debug("SMTC poll skipped: %s", exc)
                self._manager = None
                return dict(EMPTY_MEDIA)

    async def _control_async(self, action: str) -> bool:
        mgr = await self._ensure_manager()
        if mgr is None:
            return False
        session = mgr.get_current_session()
        if session is None:
            return False
        if action == "play_pause":
            return bool(await session.try_toggle_play_pause_async())
        if action == "next":
            return bool(await session.try_skip_next_async())
        if action == "prev":
            return bool(await session.try_skip_previous_async())
        return False

    def _run_control(self, action: str, fallback_vk: int) -> bool:
        if self._available and self._loop is not None:
            with self._lock:
                try:
                    if self._loop.run_until_complete(self._control_async(action)):
                        return True
                except Exception as exc:
                    logger.debug("SMTC %s fell back to VK: %s", action, exc)
                    self._manager = None
        return _send_media_vk(fallback_vk)

    def play_pause(self) -> bool:
        return self._run_control("play_pause", _VK_MEDIA_PLAY_PAUSE)

    def next_track(self) -> bool:
        return self._run_control("next", _VK_MEDIA_NEXT_TRACK)

    def prev_track(self) -> bool:
        return self._run_control("prev", _VK_MEDIA_PREV_TRACK)
