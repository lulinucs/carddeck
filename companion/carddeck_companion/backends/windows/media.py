"""Windows Global System Media Transport Controls (SMTC) metadata, live timeline,
optimized artwork caching, and direct OS playback & seek controls.

Fixes in v0.7.0:
- Artwork: raised stream read limit to 4 MB (Spotify SMTC delivers ~648 KB PNGs),
  added bounded retry when thumbnail arrives asynchronously after track change, and
  transcodes/resizes ONCE per track via Pillow into crisp ~18 KB 280x280 JPEG for
  instant rendering on Android 4.2.2 WebKit.
- Timeline: computes real live playback position from SMTC (position + elapsed since
  last_updated_time * playback_rate when playing), reports timeline_valid and can_seek
  honestly, and supports click-to-seek when enabled by the active media session.
"""

from __future__ import annotations

import asyncio
import ctypes
from datetime import datetime, timezone
import io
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

_MAX_ARTWORK_READ_BYTES = 4 * 1024 * 1024  # 4 MB read cap (Spotify PNGs are ~650 KB)
_ARTWORK_TARGET_PX = 280
_ARTWORK_JPEG_QUALITY = 84
_ARTWORK_MAX_RETRIES = 4

try:
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager as SessionManager,
        GlobalSystemMediaTransportControlsSessionPlaybackStatus as PlaybackStatus,
    )
    from winrt.windows.storage.streams import DataReader

    _WINRT_AVAILABLE = True
except Exception:
    _WINRT_AVAILABLE = False

try:
    from PIL import Image

    _PIL_AVAILABLE = True
except Exception:
    _PIL_AVAILABLE = False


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


def optimize_artwork_bytes(raw: bytes) -> Tuple[bytes, str]:
    """Resize/transcode raw cover bytes ONCE into a lightweight 280x280 JPEG for legacy WebKit."""
    if not raw:
        return (b"", "")
    if not _PIL_AVAILABLE:
        return (raw, _detect_image_mime(raw))
    try:
        with Image.open(io.BytesIO(raw)) as img:
            # Center-crop to square if slightly non-square (e.g. YouTube 16:9 thumbs)
            w, h = img.size
            if w > 0 and h > 0 and abs(w - h) > 8:
                side = min(w, h)
                left = (w - side) // 2
                top = (h - side) // 2
                img = img.crop((left, top, left + side, top + side))

            if img.mode not in ("RGB", "L"):
                if img.mode in ("RGBA", "LA") or ("transparency" in img.info):
                    bg = Image.new("RGB", img.size, (16, 20, 26))
                    rgba = img.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[3])
                    img = bg
                else:
                    img = img.convert("RGB")
            elif img.mode == "L":
                img = img.convert("RGB")

            if img.size[0] > _ARTWORK_TARGET_PX or img.size[1] > _ARTWORK_TARGET_PX:
                resample = getattr(Image, "Resampling", Image).LANCZOS
                img = img.resize((_ARTWORK_TARGET_PX, _ARTWORK_TARGET_PX), resample)

            out = io.BytesIO()
            img.save(out, format="JPEG", quality=_ARTWORK_JPEG_QUALITY, optimize=True)
            jpeg_bytes = out.getvalue()
            if jpeg_bytes:
                return (jpeg_bytes, "image/jpeg")
    except Exception as exc:
        logger.debug("Pillow artwork optimization fallback: %s", exc)
    return (raw, _detect_image_mime(raw))


class WindowsMediaBackend(MediaBackend):
    """Polls Windows SMTC for metadata, real-time progress, cached JPEG artwork, and OS controls."""

    def __init__(self) -> None:
        self._available = _WINRT_AVAILABLE
        self._lock = threading.Lock()
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None
        self._loop_ready = threading.Event()
        self._manager = None
        if self._available:
            self._start_winrt_loop()

        self._art_key: Tuple[str, str, str] = ("", "", "")
        self._art_bytes: Optional[bytes] = None
        self._art_mime: str = ""
        self._art_rev: int = 0
        self._art_retries: int = 0

        self._last_start_sec: float = 0.0
        self._last_dur_sec: float = 0.0
        self._last_can_seek: bool = False

    def _start_winrt_loop(self) -> None:
        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._loop_ready.set()
            try:
                loop.run_forever()
            finally:
                loop.close()
                self._loop = None

        self._loop_thread = threading.Thread(target=_runner, name="carddeck-winrt-media", daemon=True)
        self._loop_thread.start()
        self._loop_ready.wait(timeout=2.0)

    def _run_coro(self, coro: Any, timeout: float = 2.5) -> Any:
        loop = self._loop
        if loop is None or loop.is_closed():
            coro.close()
            raise RuntimeError("WinRT media loop not running")
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        return fut.result(timeout=timeout)

    @property
    def available(self) -> bool:
        return self._available

    def close(self) -> None:
        loop = self._loop
        if loop is not None and not loop.is_closed():
            try:
                loop.call_soon_threadsafe(loop.stop)
            except Exception:
                pass
        if self._loop_thread is not None:
            self._loop_thread.join(timeout=2.0)
            self._loop_thread = None

    def get_artwork(self) -> Tuple[Optional[bytes], str, int]:
        with self._lock:
            return (self._art_bytes, self._art_mime, self._art_rev if self._art_bytes else 0)

    async def _ensure_manager(self) -> Any:
        if self._manager is None:
            self._manager = await SessionManager.request_async()
        return self._manager

    async def _fetch_thumbnail(self, thumb_ref: Any) -> Optional[bytes]:
        if thumb_ref is None:
            return None
        stream = None
        reader = None
        try:
            stream = await thumb_ref.open_read_async()
            size = int(getattr(stream, "size", 0) or 0)
            if size <= 0 or size > _MAX_ARTWORK_READ_BYTES:
                return None
            reader = DataReader(stream.get_input_stream_at(0))
            loaded = await reader.load_async(size)
            if loaded <= 0:
                return None
            buf = bytearray(loaded)
            reader.read_bytes(buf)
            return bytes(buf)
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

    def _compute_timeline(
        self,
        session: Any,
        st: str,
        playback_info: Any,
    ) -> Tuple[float, float, int, bool, bool, float]:
        """Return (pos_sec, dur_sec, tl_ts_ms, timeline_valid, can_seek, playback_rate)."""
        now_ms = int(time.time() * 1000)
        can_seek = False
        rate = 1.0
        try:
            if playback_info is not None:
                controls = getattr(playback_info, "controls", None)
                if controls is not None:
                    can_seek = bool(getattr(controls, "is_playback_position_enabled", False))
                pb_rate = getattr(playback_info, "playback_rate", None)
                if isinstance(pb_rate, (int, float)) and 0.25 <= float(pb_rate) <= 4.0:
                    rate = float(pb_rate)
        except Exception:
            pass

        try:
            tl = session.get_timeline_properties()
            if tl is None:
                self._last_can_seek = False
                return (-1.0, -1.0, now_ms, False, False, rate)

            start_s = tl.start_time.total_seconds() if tl.start_time is not None else 0.0
            end_s = tl.end_time.total_seconds() if tl.end_time is not None else 0.0
            pos_raw_s = tl.position.total_seconds() if tl.position is not None else 0.0

            dur_s = end_s - start_s
            if dur_s <= 1.0 or dur_s > 86400.0:
                self._last_can_seek = False
                return (-1.0, -1.0, now_ms, False, False, rate)

            base_pos = max(0.0, pos_raw_s - start_s)
            live_pos = base_pos

            if st == "PLAY":
                last_upd = getattr(tl, "last_updated_time", None)
                if isinstance(last_upd, datetime) and last_upd.year >= 2000:
                    if last_upd.tzinfo is None:
                        last_upd = last_upd.replace(tzinfo=timezone.utc)
                    now_utc = datetime.now(timezone.utc)
                    elapsed = (now_utc - last_upd).total_seconds()
                    if 0.0 <= elapsed <= (dur_s + 10.0):
                        live_pos = base_pos + (elapsed * rate)

            live_pos = max(0.0, min(dur_s, live_pos))
            self._last_start_sec = start_s
            self._last_dur_sec = dur_s
            self._last_can_seek = can_seek
            return (round(live_pos, 2), round(dur_s, 2), now_ms, True, can_seek, rate)
        except Exception as exc:
            logger.debug("SMTC timeline skipped: %s", exc)
            self._last_can_seek = False
            return (-1.0, -1.0, now_ms, False, False, rate)

    async def _poll_async(self) -> Dict[str, Any]:
        mgr = await self._ensure_manager()
        if mgr is None:
            return dict(EMPTY_MEDIA)

        session = mgr.get_current_session()
        if session is None:
            if self._art_bytes is not None or self._art_key != ("", "", ""):
                self._art_key = ("", "", "")
                self._art_bytes = None
                self._art_mime = ""
                self._art_retries = 0
                self._art_rev += 1
            self._last_can_seek = False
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
        album = ""
        thumb_ref = None
        try:
            props = await session.try_get_media_properties_async()
            if props is not None:
                title = (props.title or "").strip()
                artist = (props.artist or "").strip()
                album = (props.album_title or "").strip()
                thumb_ref = getattr(props, "thumbnail", None)
        except Exception:
            pass

        pos_s, dur_s, tl_ts, tl_valid, can_seek, rate = self._compute_timeline(session, st, playback_info)
        app = _normalize_source_app(session.source_app_user_model_id or "")

        # Refresh artwork on track change, with bounded retry if Spotify/player delivers cover late
        art_key = (title, artist, app)
        if art_key != self._art_key:
            self._art_key = art_key
            self._art_bytes = None
            self._art_mime = ""
            self._art_retries = 0
            self._art_rev += 1

        if (title or artist) and self._art_bytes is None and self._art_retries < _ARTWORK_MAX_RETRIES:
            self._art_retries += 1
            raw_img = await self._fetch_thumbnail(thumb_ref)
            if raw_img:
                opt_bytes, opt_mime = optimize_artwork_bytes(raw_img)
                if opt_bytes:
                    self._art_bytes = opt_bytes
                    self._art_mime = opt_mime
                    self._art_rev += 1
                    logger.debug(
                        "Cached artwork for '%s' (%d KB raw -> %d KB %s)",
                        title[:32],
                        len(raw_img) // 1024,
                        len(opt_bytes) // 1024,
                        opt_mime,
                    )

        return {
            "st": st,
            "title": title,
            "artist": artist,
            "album": album,
            "app": app,
            "pos": pos_s,
            "dur": dur_s,
            "tl_ts": tl_ts,
            "timeline_valid": tl_valid,
            "can_seek": can_seek,
            "rate": rate,
            "art_rev": self._art_rev if self._art_bytes else 0,
        }

    def poll(self) -> Dict[str, Any]:
        if not self._available or self._loop is None:
            return dict(EMPTY_MEDIA)
        with self._lock:
            try:
                return self._run_coro(self._poll_async(), timeout=2.5)
            except Exception as exc:
                logger.debug("SMTC poll skipped: %s", exc)
                self._manager = None
                return dict(EMPTY_MEDIA)

    async def _control_async(self, action: str, arg: float = 0.0) -> bool:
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
        if action == "seek":
            pb = session.get_playback_info()
            controls = getattr(pb, "controls", None) if pb is not None else None
            if controls is None or not getattr(controls, "is_playback_position_enabled", False):
                return False
            clamped = max(0.0, min(self._last_dur_sec, arg)) if self._last_dur_sec > 0 else max(0.0, arg)
            ticks_100ns = int(round((self._last_start_sec + clamped) * 10_000_000.0))
            return bool(await session.try_change_playback_position_async(ticks_100ns))
        return False

    def _run_control(self, action: str, fallback_vk: Optional[int], arg: float = 0.0) -> bool:
        if self._available and self._loop is not None:
            with self._lock:
                try:
                    if self._run_coro(self._control_async(action, arg), timeout=1.8):
                        return True
                except Exception as exc:
                    logger.debug("SMTC %s failed: %s", action, exc)
                    self._manager = None
        if fallback_vk is not None:
            return _send_media_vk(fallback_vk)
        return False

    def play_pause(self) -> bool:
        return self._run_control("play_pause", _VK_MEDIA_PLAY_PAUSE)

    def next_track(self) -> bool:
        return self._run_control("next", _VK_MEDIA_NEXT_TRACK)

    def prev_track(self) -> bool:
        return self._run_control("prev", _VK_MEDIA_PREV_TRACK)

    def seek_to(self, position_sec: float) -> bool:
        return self._run_control("seek", None, arg=float(position_sec))
