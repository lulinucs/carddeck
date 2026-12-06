"""Linux MPRIS2 D-Bus media backend (Now Playing, live timeline, artwork optimization, seek & controls).

Primary path: `dbus-next` async session bus on a dedicated background thread (zero subprocess
overhead, full access to `org.mpris.MediaPlayer2.*` properties and methods).
Fallback path: `playerctl` CLI when `dbus-next` is unavailable.
"""

from __future__ import annotations

import asyncio
import base64
import io
import logging
import os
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
_MPRIS_PROPS_MATCH_RULE = (
    "type='signal',"
    "interface='org.freedesktop.DBus.Properties',"
    "member='PropertiesChanged',"
    "path='/org/mpris/MediaPlayer2'"
)

_MAX_ARTWORK_READ_BYTES = 4 * 1024 * 1024
_ARTWORK_TARGET_PX = 280
_ARTWORK_JPEG_QUALITY = 84
_ARTWORK_MAX_RETRIES = 6
_SIGNAL_ART_CACHE_LIMIT = 32

try:
    from dbus_next import MessageType, Variant  # type: ignore
    from dbus_next.aio import MessageBus  # type: ignore
    from dbus_next.constants import BusType  # type: ignore
    from dbus_next.message import Message  # type: ignore

    _DBUS_NEXT_AVAILABLE = True
except Exception:
    MessageType = None  # type: ignore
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


def _normalize_art_url(art_url: str) -> str:
    clean = (art_url or "").strip()
    if not clean:
        return ""
    # Spotify's Linux desktop client occasionally reports open.spotify.com/image/<id>
    # instead of the actual i.scdn.co CDN host.
    if clean.startswith("https://open.spotify.com/image/"):
        return "https://i.scdn.co/image/" + clean[len("https://open.spotify.com/image/") :]
    if clean.startswith("http://open.spotify.com/image/"):
        return "https://i.scdn.co/image/" + clean[len("http://open.spotify.com/image/") :]
    return clean


def _file_stamp(path: Path) -> Optional[Tuple[str, int, int, int]]:
    try:
        st = path.stat()
        if not path.is_file() or st.st_size <= 0 or st.st_size > _MAX_ARTWORK_READ_BYTES:
            return None
        return (str(path), int(st.st_ino), int(st.st_mtime_ns), int(st.st_size))
    except OSError:
        return None


def _firefox_mpris_dirs() -> List[Path]:
    home = Path.home()
    xdg_cfg = Path(os.environ.get("XDG_CONFIG_HOME") or (home / ".config"))
    candidates = [
        xdg_cfg / "mozilla" / "firefox" / "firefox-mpris",
        home / ".config" / "mozilla" / "firefox" / "firefox-mpris",
        home / ".mozilla" / "firefox" / "firefox-mpris",
        home / ".var" / "app" / "org.mozilla.firefox" / "config" / "mozilla" / "firefox" / "firefox-mpris",
        home / ".var" / "app" / "org.mozilla.firefox" / ".mozilla" / "firefox" / "firefox-mpris",
        home / "snap" / "firefox" / "common" / ".config" / "mozilla" / "firefox" / "firefox-mpris",
        home / "snap" / "firefox" / "common" / ".mozilla" / "firefox" / "firefox-mpris",
    ]
    seen: set[str] = set()
    existing: List[Path] = []
    for d in candidates:
        key = str(d)
        if key in seen:
            continue
        seen.add(key)
        try:
            if d.is_dir():
                existing.append(d)
        except OSError:
            continue
    return existing


def _find_firefox_mpris_artwork(
    pid: Optional[int] = None,
    dirs: Optional[List[Path]] = None,
) -> Optional[Tuple[Path, Tuple[str, int, int, int]]]:
    """Locate Firefox's local MPRIS cached cover file (`<pid>_<seq>.png`) when D-Bus drops `mpris:artUrl`."""
    search_dirs = dirs if dirs is not None else _firefox_mpris_dirs()
    pattern = f"{int(pid)}_*" if (isinstance(pid, int) and pid > 0) else "*_*"
    best: Optional[Tuple[int, str, Path, Tuple[str, int, int, int]]] = None
    for d in search_dirs:
        try:
            for entry in d.glob(pattern):
                stamp = _file_stamp(entry)
                if stamp is None:
                    continue
                mtime_ns = stamp[2]
                cand = (mtime_ns, entry.name, entry, stamp)
                if best is None or cand[:2] > best[:2]:
                    best = cand
        except OSError:
            continue
    if best is None:
        return None
    return (best[2], best[3])


def _fetch_artwork_url(art_url: str) -> Optional[bytes]:
    clean = _normalize_art_url(art_url)
    if not clean:
        return None
    parsed = urlparse(clean)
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
        if scheme == "data":
            header, sep, payload = clean.partition(",")
            if not sep or ";base64" not in header.lower():
                return None
            # Quick bound check before decoding
            if len(payload) > (_MAX_ARTWORK_READ_BYTES * 4 // 3) + 64:
                return None
            raw = base64.b64decode(payload, validate=False)
            if 0 < len(raw) <= _MAX_ARTWORK_READ_BYTES:
                return raw
            return None
        if scheme in ("http", "https"):
            # Local MPRIS players like Spotify use https://i.scdn.co/... and local
            # servers may use http://127.0.0.1.
            req = Request(clean, headers={"User-Agent": "CardDeckCompanion/1.0"})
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
        self._art_lock = threading.Lock()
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

        # Accessed exclusively on the asyncio D-Bus thread
        self._signal_art_urls: Dict[Tuple[str, str], str] = {}
        self._bus_pids: Dict[str, int] = {}

        # Artwork cache & resilience state (mutated on poll thread; bytes/mime/rev guarded by _art_lock)
        self._art_track_key: Tuple[str, str, str] = ("", "", "")
        self._art_source: str = ""
        self._art_last_failed_source: str = ""
        self._art_retries: int = 0
        self._last_ff_art_stamp: Optional[Tuple[str, int, int, int]] = None
        self._last_ff_art_album_key: Tuple[str, str] = ("", "")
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
        with self._art_lock:
            return (self._art_bytes, self._art_mime, self._art_rev if self._art_bytes else 0)

    def _current_art_rev(self) -> int:
        with self._art_lock:
            return self._art_rev if self._art_bytes else 0

    def _clear_artwork(self) -> None:
        with self._art_lock:
            had_art = self._art_bytes is not None
            if had_art or self._art_track_key != ("", "", ""):
                self._art_bytes = None
                self._art_mime = ""
                self._art_rev += 1
        self._art_track_key = ("", "", "")
        self._art_source = ""
        self._art_last_failed_source = ""
        self._art_retries = 0

    def _update_artwork(
        self,
        title: str,
        artist: str,
        app: str,
        art_url: str,
        album: str = "",
        firefox_pid: Optional[int] = None,
        is_firefox: bool = False,
        firefox_dirs: Optional[List[Path]] = None,
    ) -> int:
        """Refresh cached JPEG artwork without wiping valid covers when players drop `mpris:artUrl`."""
        track_key = (title, artist, app)
        if track_key != self._art_track_key:
            self._art_track_key = track_key
            self._art_source = ""
            self._art_last_failed_source = ""
            self._art_retries = 0
            with self._art_lock:
                self._art_bytes = None
                self._art_mime = ""
                self._art_rev += 1

        candidate_url = _normalize_art_url(art_url)
        ff_stamp: Optional[Tuple[str, int, int, int]] = None

        # Validate file:// URLs (e.g. a cached signal pointing to a deleted Firefox temp PNG)
        if candidate_url:
            parsed = urlparse(candidate_url)
            if (parsed.scheme or "").lower() == "file":
                fpath = Path(unquote(parsed.path))
                stamp = _file_stamp(fpath)
                if stamp is None:
                    candidate_url = ""
                elif "firefox-mpris" in str(fpath):
                    ff_stamp = stamp

        # Fallback for Firefox on Linux: Firefox writes `<pid>_<seq>.png` to firefox-mpris/
        # and frequently omits `mpris:artUrl` from subsequent D-Bus Metadata updates.
        if not candidate_url and (is_firefox or app == "Firefox") and self._current_art_rev() == 0:
            found = _find_firefox_mpris_artwork(pid=firefox_pid, dirs=firefox_dirs)
            if found is not None:
                ff_path, stamp = found
                same_album = bool(album) and (album, artist) == self._last_ff_art_album_key
                if self._last_ff_art_stamp is None or stamp != self._last_ff_art_stamp or same_album:
                    candidate_url = ff_path.as_uri()
                    ff_stamp = stamp

        # Never wipe already-loaded artwork for the same track when `mpris:artUrl` disappears.
        if not candidate_url:
            return self._current_art_rev()

        source_token = f"{candidate_url}|{ff_stamp}" if ff_stamp is not None else candidate_url
        if source_token == self._art_source and self._current_art_rev() > 0:
            return self._current_art_rev()

        if source_token != self._art_last_failed_source:
            self._art_last_failed_source = source_token
            self._art_retries = 0

        if self._art_retries >= _ARTWORK_MAX_RETRIES:
            return self._current_art_rev()

        self._art_retries += 1
        raw_img = _fetch_artwork_url(candidate_url)
        if raw_img:
            opt_bytes, opt_mime = optimize_artwork_bytes(raw_img)
            if opt_bytes:
                with self._art_lock:
                    self._art_bytes = opt_bytes
                    self._art_mime = opt_mime
                    self._art_rev += 1
                    rev = self._art_rev
                self._art_source = source_token
                self._art_retries = 0
                if ff_stamp is not None:
                    self._last_ff_art_stamp = ff_stamp
                    self._last_ff_art_album_key = (album, artist)
                logger.debug(
                    "Cached Linux artwork for '%s' (%d KB raw -> %d KB %s)",
                    title[:32],
                    len(raw_img) // 1024,
                    len(opt_bytes) // 1024,
                    opt_mime,
                )
                return rev

        return self._current_art_rev()

    # ------------------------------------------------------------------
    # dbus-next implementation
    # ------------------------------------------------------------------

    def _on_dbus_message(self, msg: Any) -> None:
        """Capture transient `mpris:artUrl` values from PropertiesChanged signals (runs on D-Bus loop)."""
        try:
            if MessageType is None or msg.message_type != MessageType.SIGNAL:
                return
            if msg.interface != _DBUS_PROPS_IFACE or msg.member != "PropertiesChanged":
                return
            if msg.path != _MPRIS_PATH:
                return
            body = msg.body
            if not body or len(body) < 2 or body[0] != _MPRIS_PLAYER_IFACE:
                return
            changed = _unwrap_variant(body[1])
            if not isinstance(changed, dict):
                return
            meta = changed.get("Metadata")
            if not isinstance(meta, dict):
                return
            art_url = _normalize_art_url(str(meta.get("mpris:artUrl", "") or ""))
            if not art_url:
                return
            title = str(meta.get("xesam:title", "") or "").strip()
            raw_artist = meta.get("xesam:artist", "")
            if isinstance(raw_artist, list):
                artist = ", ".join(str(a).strip() for a in raw_artist if str(a).strip())
            else:
                artist = str(raw_artist or "").strip()
            if not (title or artist):
                return
            key = (title, artist)
            self._signal_art_urls.pop(key, None)
            self._signal_art_urls[key] = art_url
            while len(self._signal_art_urls) > _SIGNAL_ART_CACHE_LIMIT:
                oldest = next(iter(self._signal_art_urls))
                self._signal_art_urls.pop(oldest, None)
        except Exception as exc:
            logger.debug("MPRIS signal inspect skipped: %s", exc)
        return None

    async def _ensure_bus(self) -> Any:
        if self._bus is not None and getattr(self._bus, "connected", False):
            return self._bus
        bus = await MessageBus(bus_type=BusType.SESSION).connect()
        bus.add_message_handler(self._on_dbus_message)
        try:
            await bus.call(
                Message(
                    destination="org.freedesktop.DBus",
                    path="/org/freedesktop/DBus",
                    interface="org.freedesktop.DBus",
                    member="AddMatch",
                    signature="s",
                    body=[_MPRIS_PROPS_MATCH_RULE],
                )
            )
        except Exception as exc:
            logger.debug("MPRIS AddMatch skipped: %s", exc)
        self._bus = bus
        self._bus_pids.clear()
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

    async def _get_bus_pid(self, bus_name: str) -> Optional[int]:
        cached = self._bus_pids.get(bus_name)
        if cached is not None:
            return cached
        body = await self._dbus_call(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetConnectionUnixProcessID",
            signature="s",
            body=[bus_name],
        )
        if body and isinstance(body[0], int) and body[0] > 0:
            self._bus_pids[bus_name] = int(body[0])
            return int(body[0])
        return None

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

    async def _poll_dbus_async(self) -> Tuple[Dict[str, Any], str, Optional[int], bool]:
        players = await self._list_mpris_players()
        if not players:
            self._active_bus_name = ""
            self._last_track_id = ""
            self._last_can_seek = False
            self._bus_pids.clear()
            return (dict(EMPTY_MEDIA), "", None, False)

        # Prune cached PIDs for exited players
        active_set = set(players)
        for stale_name in [k for k in self._bus_pids if k not in active_set]:
            self._bus_pids.pop(stale_name, None)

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
            return (dict(EMPTY_MEDIA), "", None, False)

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
        art_url = _normalize_art_url(str(meta.get("mpris:artUrl", "") or ""))
        track_id = str(meta.get("mpris:trackid", "") or "").strip()
        app = _normalize_player_name(chosen["bus_name"], chosen["identity"])
        is_firefox = app == "Firefox" or "firefox" in chosen["bus_name"].lower()

        # Recover transient `mpris:artUrl` captured via PropertiesChanged signal
        if not art_url and (title or artist):
            cached_url = self._signal_art_urls.get((title, artist), "")
            if cached_url:
                art_url = cached_url

        player_pid: Optional[int] = None
        if is_firefox and not art_url and (title or artist):
            player_pid = await self._get_bus_pid(chosen["bus_name"])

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

        snapshot = {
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
            "art_rev": 0,
        }
        return (snapshot, art_url, player_pid, is_firefox)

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

            clean_title = title.strip()
            clean_artist = artist.strip()
            clean_album = album.strip()
            if clean_title or clean_artist:
                art_rev = self._update_artwork(
                    clean_title,
                    clean_artist,
                    app,
                    art_url.strip(),
                    album=clean_album,
                    is_firefox=(app == "Firefox"),
                )
            else:
                self._clear_artwork()
                art_rev = 0

            return {
                "st": st,
                "title": clean_title,
                "artist": clean_artist,
                "album": clean_album,
                "app": app,
                "pos": round(pos_s, 2) if tl_valid else -1.0,
                "dur": round(dur_s, 2) if tl_valid else -1.0,
                "tl_ts": now_ms,
                "timeline_valid": tl_valid,
                "can_seek": tl_valid,
                "rate": 1.0,
                "art_rev": art_rev,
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
                    snapshot, art_url, player_pid, is_firefox = self._run_coro(
                        self._poll_dbus_async(), timeout=2.0
                    )
                except Exception as exc:
                    logger.debug("MPRIS D-Bus poll skipped: %s", exc)
                    if self._bus is not None:
                        try:
                            self._bus.disconnect()
                        except Exception:
                            pass
                        self._bus = None
                else:
                    if snapshot.get("title") or snapshot.get("artist"):
                        snapshot["art_rev"] = self._update_artwork(
                            snapshot["title"],
                            snapshot["artist"],
                            snapshot["app"],
                            art_url,
                            album=snapshot.get("album", ""),
                            firefox_pid=player_pid,
                            is_firefox=is_firefox,
                        )
                    else:
                        self._clear_artwork()
                        snapshot["art_rev"] = 0
                    return snapshot
            return self._poll_playerctl()

    def _run_control(self, action: str, playerctl_args: List[str], arg: float = 0.0) -> bool:
        with self._lock:
            if self._dbus_available and self._loop is not None:
                try:
                    if self._run_coro(self._control_dbus_async(action, arg), timeout=1.8):
                        return True
                except Exception as exc:
                    logger.debug("MPRIS D-Bus %s failed: %s", action, exc)
                    if self._bus is not None:
                        try:
                            self._bus.disconnect()
                        except Exception:
                            pass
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
