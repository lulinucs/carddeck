"""Linux MPRIS2 D-Bus media backend (Now Playing, live timeline, artwork optimization, seek & controls).

Primary path: `dbus-next` async session bus on a dedicated background thread (zero subprocess
overhead, full access to `org.mpris.MediaPlayer2.*` properties and methods).
Fallback path: `playerctl` CLI when `dbus-next` is unavailable.
"""

from __future__ import annotations

import asyncio
import io
import logging
from pathlib import Path
import shutil
import subprocess
import threading
import time
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen

from ..base import EMPTY_MEDIA, MediaBackend

logger = logging.getLogger("carddeck.linux.media")

_MPRIS_PREFIX = "org.mpris.MediaPlayer2."
_MPRIS_PATH = "/org/mpris/MediaPlayer2"
_MPRIS_ROOT_IFACE = "org.mpris.MediaPlayer2"
_MPRIS_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
_DBUS_PROPS_IFACE = "org.freedesktop.DBus.Properties"

_MAX_ARTWORK_READ_BYTES = 4 * 1024 * 1024
_ARTWORK_TARGET_PX = 280
_ARTWORK_JPEG_QUALITY = 84

try:
    from dbus_next import Variant  # type: ignore
    from dbus_next.aio import MessageBus  # type: ignore
    from dbus_next.constants import BusType  # type: ignore
    from dbus_next.message import Message  # type: ignore

    _DBUS_NEXT_AVAILABLE = True
except Exception:
    _DBUS_NEXT_AVAILABLE = False

try:
    from PIL import Image

    _PIL_AVAILABLE = True
except Exception:
    _PIL_AVAILABLE = False


def _unwrap_variant(val: Any) -> Any:
    if hasattr(val, "value"):
        val = val.value
    if isinstance(val, dict):
        return {k: _unwrap_variant(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_unwrap_variant(v) for v in val]
    return val


def _normalize_player_name(bus_name: str, identity: str = "") -> str:
    raw = (identity or "").strip()
    if not raw and bus_name.startswith(_MPRIS_PREFIX):
        raw = bus_name[len(_MPRIS_PREFIX) :].split(".", 1)[0]
    low = raw.lower()
    if "spotify" in low:
        return "Spotify"
    if "firefox" in low:
        return "Firefox"
    if "chromium" in low:
        return "Chromium"
    if "chrome" in low:
        return "Chrome"
    if "brave" in low:
        return "Brave"
    if "vlc" in low:
        return "VLC"
    if "mpv" in low:
        return "mpv"
    if "rhythmbox" in low:
        return "Rhythmbox"
    if "amberol" in low:
        return "Amberol"
    if not raw:
        return ""
    return raw[:16]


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


def _fetch_artwork_url(art_url: str) -> Optional[bytes]:
    if not art_url:
        return None
    parsed = urlparse(art_url.strip())
    scheme = (parsed.scheme or "").lower()
    try:
        if scheme == "file":
            path = Path(unquote(parsed.path))
            if not path.is_file():
                return None
            size = path.stat().st_size
            if size <= 0 or size > _MAX_ARTWORK_READ_BYTES:
                return None
            return path.read_bytes()
        if scheme in ("http", "https"):
            # Reject private/loopback SSRF edge cases? Actually local MPRIS players like
            # Spotify use https://i.scdn.co/... and local servers may use http://127.0.0.1.
            req = Request(art_url, headers={"User-Agent": "CardDeckCompanion/1.0"})
            with urlopen(req, timeout=3.0) as resp:
                data = resp.read(_MAX_ARTWORK_READ_BYTES + 1)
                if 0 < len(data) <= _MAX_ARTWORK_READ_BYTES:
                    return data
    except Exception as exc:
        logger.debug("MPRIS artwork fetch skipped (%s): %s", scheme, exc)
    return None


class LinuxMediaBackend(MediaBackend):
    """MPRIS2 media metadata, artwork, timeline, and playback controller for Linux."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._playerctl = shutil.which("playerctl")
        self._dbus_available = _DBUS_NEXT_AVAILABLE
        self._available = bool(self._dbus_available or self._playerctl)

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._loop_thread: Optional[threading.Thread] = None
        self._loop_ready = threading.Event()
        self._bus: Any = None

        self._active_bus_name: str = ""
        self._last_track_id: str = ""
        self._last_dur_sec: float = 0.0
        self._last_can_seek: bool = False

        self._art_key: Tuple[str, str, str, str] = ("", "", "", "")
        self._art_bytes: Optional[bytes] = None
        self._art_mime: str = ""
        self._art_rev: int = 0

        if self._dbus_available:
            self._start_dbus_loop()

    @property
    def available(self) -> bool:
        return self._available

    def _start_dbus_loop(self) -> None:
        def _runner() -> None:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._loop_ready.set()
            try:
                loop.run_forever()
            finally:
                if self._bus is not None:
                    try:
                        self._bus.disconnect()
                    except Exception:
                        pass
                    self._bus = None
                loop.close()
                self._loop = None

        self._loop_thread = threading.Thread(target=_runner, name="carddeck-mpris-media", daemon=True)
        self._loop_thread.start()
        self._loop_ready.wait(timeout=2.0)

    def _run_coro(self, coro: Any, timeout: float = 2.0) -> Any:
        loop = self._loop
        if loop is None or loop.is_closed():
            coro.close()
            raise RuntimeError("MPRIS D-Bus loop not running")
        fut = asyncio.run_coroutine_threadsafe(coro, loop)
        return fut.result(timeout=timeout)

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

    def _clear_artwork(self) -> None:
        if self._art_bytes is not None or self._art_key != ("", "", "", ""):
            self._art_key = ("", "", "", "")
            self._art_bytes = None
            self._art_mime = ""
            self._art_rev += 1

    def _update_artwork(self, title: str, artist: str, app: str, art_url: str) -> None:
        key = (title, artist, app, art_url)
        if key == self._art_key:
            return
        self._art_key = key
        self._art_bytes = None
        self._art_mime = ""
        self._art_rev += 1

        if art_url:
            raw_img = _fetch_artwork_url(art_url)
            if raw_img:
                opt_bytes, opt_mime = optimize_artwork_bytes(raw_img)
                if opt_bytes:
                    self._art_bytes = opt_bytes
                    self._art_mime = opt_mime
                    self._art_rev += 1

    # ------------------------------------------------------------------
    # dbus-next implementation
    # ------------------------------------------------------------------

    async def _ensure_bus(self) -> Any:
        if self._bus is not None and getattr(self._bus, "connected", False):
            return self._bus
        self._bus = await MessageBus(bus_type=BusType.SESSION).connect()
        return self._bus

    async def _dbus_call(
        self,
        destination: str,
        path: str,
        interface: str,
        member: str,
        signature: str = "",
        body: Optional[List[Any]] = None,
    ) -> Any:
        bus = await self._ensure_bus()
        msg = Message(
            destination=destination,
            path=path,
            interface=interface,
            member=member,
            signature=signature,
            body=body or [],
        )
        reply = await bus.call(msg)
        if reply is None or reply.message_type.name == "ERROR":
            return None
        return reply.body

    async def _list_mpris_players(self) -> List[str]:
        body = await self._dbus_call(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "ListNames",
        )
        if not body or not isinstance(body[0], list):
            return []
        return [name for name in body[0] if isinstance(name, str) and name.startswith(_MPRIS_PREFIX)]

    async def _inspect_player(self, bus_name: str) -> Optional[Dict[str, Any]]:
        props_body = await self._dbus_call(
            bus_name,
            _MPRIS_PATH,
            _DBUS_PROPS_IFACE,
            "GetAll",
            signature="s",
            body=[_MPRIS_PLAYER_IFACE],
        )
        if not props_body or not isinstance(props_body[0], dict):
            return None
        props = _unwrap_variant(props_body[0])

        id_body = await self._dbus_call(
            bus_name,
            _MPRIS_PATH,
            _DBUS_PROPS_IFACE,
            "Get",
            signature="ss",
            body=[_MPRIS_ROOT_IFACE, "Identity"],
        )
        identity = str(_unwrap_variant(id_body[0])) if id_body else ""

        # Explicitly query Position because many players omit Position in GetAll or require Get()
        pos_body = await self._dbus_call(
            bus_name,
            _MPRIS_PATH,
            _DBUS_PROPS_IFACE,
            "Get",
            signature="ss",
            body=[_MPRIS_PLAYER_IFACE, "Position"],
        )
        if pos_body:
            props["Position"] = _unwrap_variant(pos_body[0])

        return {"bus_name": bus_name, "identity": identity, "props": props}

    async def _poll_dbus_async(self) -> Dict[str, Any]:
        players = await self._list_mpris_players()
        if not players:
            self._active_bus_name = ""
            self._last_track_id = ""
            self._last_can_seek = False
            self._clear_artwork()
            return dict(EMPTY_MEDIA)

        inspected: List[Dict[str, Any]] = []
        for bus_name in players:
            try:
                info = await self._inspect_player(bus_name)
                if info is not None:
                    inspected.append(info)
            except Exception:
                continue

        if not inspected:
            self._active_bus_name = ""
            self._last_track_id = ""
            self._last_can_seek = False
            self._clear_artwork()
            return dict(EMPTY_MEDIA)

        # Pick best active player: Playing > previous active (if still paused/playing) > Paused > first
        def _rank(item: Dict[str, Any]) -> Tuple[int, int]:
            pb = str(item["props"].get("PlaybackStatus", "")).lower()
            meta = item["props"].get("Metadata") or {}
            has_title = 1 if meta.get("xesam:title") else 0
            is_prev = 1 if item["bus_name"] == self._active_bus_name else 0
            if pb == "playing":
                return (0, -is_prev)
            if pb == "paused":
                return (1, -(is_prev * 2 + has_title))
            return (2, -has_title)

        inspected.sort(key=_rank)
        chosen = inspected[0]
        self._active_bus_name = chosen["bus_name"]

        props = chosen["props"]
        raw_st = str(props.get("PlaybackStatus", "")).lower()
        if raw_st == "playing":
            st = "PLAY"
        elif raw_st == "paused":
            st = "PAUSE"
        elif raw_st == "stopped":
            st = "STOP"
        else:
            st = "NONE"

        meta = props.get("Metadata") or {}
        title = str(meta.get("xesam:title", "") or "").strip()
        raw_artist = meta.get("xesam:artist", "")
        if isinstance(raw_artist, list):
            artist = ", ".join(str(a).strip() for a in raw_artist if str(a).strip())
        else:
            artist = str(raw_artist or "").strip()
        album = str(meta.get("xesam:album", "") or "").strip()
        art_url = str(meta.get("mpris:artUrl", "") or "").strip()
        track_id = str(meta.get("mpris:trackid", "") or "").strip()
        app = _normalize_player_name(chosen["bus_name"], chosen["identity"])

        # Timeline
        now_ms = int(time.time() * 1000)
        length_us = meta.get("mpris:length")
        pos_us = props.get("Position")
        can_seek = bool(props.get("CanSeek", False))
        raw_rate = props.get("Rate", 1.0)
        rate = float(raw_rate) if isinstance(raw_rate, (int, float)) and 0.25 <= float(raw_rate) <= 4.0 else 1.0

        dur_s = -1.0
        pos_s = -1.0
        tl_valid = False
        if isinstance(length_us, (int, float)) and length_us > 1_000_000:
            dur_s = float(length_us) / 1_000_000.0
            if dur_s <= 86400.0:
                if isinstance(pos_us, (int, float)) and pos_us >= 0:
                    pos_s = max(0.0, min(dur_s, float(pos_us) / 1_000_000.0))
                else:
                    pos_s = 0.0
                tl_valid = True
            else:
                dur_s = -1.0

        self._last_track_id = track_id
        self._last_dur_sec = dur_s if tl_valid else 0.0
        self._last_can_seek = can_seek and tl_valid

        if title or artist:
            self._update_artwork(title, artist, app, art_url)
        else:
            self._clear_artwork()

        return {
            "st": st,
            "title": title,
            "artist": artist,
            "album": album,
            "app": app,
            "pos": round(pos_s, 2) if tl_valid else -1.0,
            "dur": round(dur_s, 2) if tl_valid else -1.0,
            "tl_ts": now_ms,
            "timeline_valid": tl_valid,
            "can_seek": self._last_can_seek,
            "rate": rate,
            "art_rev": self._art_rev if self._art_bytes else 0,
        }

    async def _control_dbus_async(self, action: str, arg: float = 0.0) -> bool:
        target = self._active_bus_name
        if not target:
            players = await self._list_mpris_players()
            if not players:
                return False
            target = players[0]
            self._active_bus_name = target

        if action == "play_pause":
            res = await self._dbus_call(target, _MPRIS_PATH, _MPRIS_PLAYER_IFACE, "PlayPause")
            return res is not None
        if action == "next":
            res = await self._dbus_call(target, _MPRIS_PATH, _MPRIS_PLAYER_IFACE, "Next")
            return res is not None
        if action == "prev":
            res = await self._dbus_call(target, _MPRIS_PATH, _MPRIS_PLAYER_IFACE, "Previous")
            return res is not None
        if action == "seek":
            if not self._last_can_seek or not self._last_track_id:
                return False
            clamped = max(0.0, min(self._last_dur_sec, arg)) if self._last_dur_sec > 0 else max(0.0, arg)
            pos_us = int(round(clamped * 1_000_000.0))
            res = await self._dbus_call(
                target,
                _MPRIS_PATH,
                _MPRIS_PLAYER_IFACE,
                "SetPosition",
                signature="ox",
                body=[self._last_track_id, pos_us],
            )
            return res is not None
        return False

    # ------------------------------------------------------------------
    # playerctl fallback
    # ------------------------------------------------------------------

    def _poll_playerctl(self) -> Dict[str, Any]:
        if not self._playerctl:
            return dict(EMPTY_MEDIA)
        try:
            fmt = "{{status}}\t{{title}}\t{{artist}}\t{{album}}\t{{playerName}}\t{{position}}\t{{mpris:length}}\t{{mpris:artUrl}}"
            res = subprocess.run(
                [self._playerctl, "metadata", "--format", fmt],
                capture_output=True,
                text=True,
                timeout=1.5,
            )
            if res.returncode != 0 or not res.stdout.strip():
                self._clear_artwork()
                return dict(EMPTY_MEDIA)
            parts = res.stdout.rstrip("\n").split("\t")
            while len(parts) < 8:
                parts.append("")
            raw_st, title, artist, album, pname, pos_raw, dur_raw, art_url = parts[:8]
            st_low = raw_st.strip().lower()
            st = "PLAY" if st_low == "playing" else ("PAUSE" if st_low == "paused" else ("STOP" if st_low == "stopped" else "NONE"))
            app = _normalize_player_name("", pname)
            now_ms = int(time.time() * 1000)

            dur_s = -1.0
            pos_s = -1.0
            tl_valid = False
            try:
                if dur_raw.strip():
                    d_val = float(dur_raw.strip()) / 1_000_000.0
                    if 1.0 < d_val <= 86400.0:
                        dur_s = d_val
                        p_val = float(pos_raw.strip()) / 1_000_000.0 if pos_raw.strip() else 0.0
                        pos_s = max(0.0, min(dur_s, p_val))
                        tl_valid = True
            except ValueError:
                pass

            if title or artist:
                self._update_artwork(title.strip(), artist.strip(), app, art_url.strip())
            else:
                self._clear_artwork()

            return {
                "st": st,
                "title": title.strip(),
                "artist": artist.strip(),
                "album": album.strip(),
                "app": app,
                "pos": round(pos_s, 2) if tl_valid else -1.0,
                "dur": round(dur_s, 2) if tl_valid else -1.0,
                "tl_ts": now_ms,
                "timeline_valid": tl_valid,
                "can_seek": tl_valid,
                "rate": 1.0,
                "art_rev": self._art_rev if self._art_bytes else 0,
            }
        except Exception as exc:
            logger.debug("playerctl poll skipped: %s", exc)
            return dict(EMPTY_MEDIA)

    def _run_playerctl(self, args: List[str]) -> bool:
        if not self._playerctl:
            return False
        try:
            res = subprocess.run([self._playerctl, *args], capture_output=True, text=True, timeout=1.5)
            return res.returncode == 0
        except Exception:
            return False

    # ------------------------------------------------------------------
    # MediaBackend interface
    # ------------------------------------------------------------------

    def poll(self) -> Dict[str, Any]:
        with self._lock:
            if self._dbus_available and self._loop is not None:
                try:
                    return self._run_coro(self._poll_dbus_async(), timeout=2.0)
                except Exception as exc:
                    logger.debug("MPRIS D-Bus poll skipped: %s", exc)
                    self._bus = None
            return self._poll_playerctl()

    def _run_control(self, action: str, playerctl_args: List[str], arg: float = 0.0) -> bool:
        with self._lock:
            if self._dbus_available and self._loop is not None:
                try:
                    if self._run_coro(self._control_dbus_async(action, arg), timeout=1.8):
                        return True
                except Exception as exc:
                    logger.debug("MPRIS D-Bus %s failed: %s", action, exc)
                    self._bus = None
            return self._run_playerctl(playerctl_args)

    def play_pause(self) -> bool:
        return self._run_control("play_pause", ["play-pause"])

    def next_track(self) -> bool:
        return self._run_control("next", ["next"])

    def prev_track(self) -> bool:
        return self._run_control("prev", ["previous"])

    def seek_to(self, position_sec: float) -> bool:
        sec = max(0.0, float(position_sec))
        return self._run_control("seek", ["position", f"{sec:.2f}"], arg=sec)
