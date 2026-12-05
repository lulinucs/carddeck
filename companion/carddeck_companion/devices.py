"""Multi-device identity, pairing, permissions, preferences, and revocation registry.

Design & security guarantees:
- Each client device (Studio tablet, Pocket smartphone, authorized browser) gets its own
  device_id, individual secret token (stored hashed with SHA-256 on disk), deterministic
  per-device HttpOnly session MAC, explicit permissions (control, remote_input), and
  independent UI preferences (theme, accent, orientation, immersive, sensitivity, etc.).
- 100% backwards-compatible with the existing Genesis GT-1440 shared token in
  config/remote_token.local.json (automatically represented as device_id='studio-legacy').
- Pairing uses short-lived (180s) single-use 6-digit PINs generated only locally (loopback / CLI)
  with strict brute-force throttling, OR direct local USB ADB provisioning.
- Revoking a device immediately invalidates its token, its HttpOnly web session cookie,
  and triggers an optional callback to drop active Pocket Remote sessions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import json
import logging
from pathlib import Path
import secrets
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Tuple

logger = logging.getLogger("carddeck.devices")

PAIR_PIN_TTL_S = 180.0
PAIR_MAX_ATTEMPTS_PER_MIN = 6
ONLINE_WINDOW_S = 35.0
LEGACY_STUDIO_DEVICE_ID = "studio-legacy"

VALID_PROFILES = ("studio", "pocket")
VALID_DEVICE_TYPES = ("tablet", "smartphone", "browser", "physical")
VALID_THEMES = ("dark", "light", "retro")
VALID_ACCENTS = ("amber", "mint", "red", "blue")
VALID_ORIENTATIONS = ("auto", "portrait", "landscape")


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def _default_prefs(profile: str) -> Dict[str, Any]:
    if profile == "pocket":
        return {
            "theme": "dark",
            "accent": "amber",
            "immersive": False,
            "keep_screen_on": True,
            "orientation": "auto",
            "sensitivity": 1.35,
            "natural_scroll": True,
        }
    return {
        "theme": "dark",
        "accent": "amber",
    }


@dataclass
class DeviceRecord:
    device_id: str
    name: str
    device_type: str = "smartphone"
    profile: str = "pocket"
    token_hash: str = ""
    permissions: Dict[str, bool] = field(default_factory=lambda: {"control": True, "remote_input": False})
    prefs: Dict[str, Any] = field(default_factory=dict)
    revoked: bool = False
    created_at: int = 0
    last_seen: int = 0
    last_ip: str = ""
    is_legacy: bool = False

    def has_permission(self, perm: str) -> bool:
        if self.revoked:
            return False
        return bool(self.permissions.get(perm, False))

    def to_storage_dict(self) -> Dict[str, Any]:
        return {
            "device_id": self.device_id,
            "name": self.name,
            "device_type": self.device_type,
            "profile": self.profile,
            "token_hash": self.token_hash,
            "permissions": {
                "control": bool(self.permissions.get("control", True)),
                "remote_input": bool(self.permissions.get("remote_input", False)),
            },
            "prefs": dict(self.prefs),
            "revoked": bool(self.revoked),
            "created_at": int(self.created_at),
            "last_seen": int(self.last_seen),
            "last_ip": self.last_ip,
        }

    def to_public_dict(self, now_ts: Optional[float] = None) -> Dict[str, Any]:
        now = time.time() if now_ts is None else now_ts
        online = (not self.revoked) and self.last_seen > 0 and (now - self.last_seen) <= ONLINE_WINDOW_S
        return {
            "device_id": self.device_id,
            "name": self.name,
            "device_type": self.device_type,
            "profile": self.profile,
            "permissions": {
                "control": bool(self.permissions.get("control", True)),
                "remote_input": bool(self.permissions.get("remote_input", False)),
            },
            "prefs": dict(self.prefs),
            "revoked": bool(self.revoked),
            "online": online,
            "created_at": int(self.created_at),
            "last_seen": int(self.last_seen),
            "last_ip": self.last_ip,
            "legacy": bool(self.is_legacy),
        }


@dataclass
class _PendingPairing:
    pin: str
    expires_at: float
    allow_remote: bool
    profile: str
    label_hint: str = ""


class DeviceRegistry:
    """Thread-safe local device registry persisted in config/devices.local.json."""

    def __init__(self, config_dir: Optional[Path], session_secret: str) -> None:
        self._lock = threading.RLock()
        self._path = (config_dir / "devices.local.json") if config_dir is not None else None
        self._session_secret = session_secret.encode("utf-8")
        self._devices: Dict[str, DeviceRecord] = {}
        self._pending_pins: Dict[str, _PendingPairing] = {}
        self._pair_attempts: Dict[str, List[float]] = {}  # ip -> timestamps
        self._on_revoke_callbacks: List[Callable[[str], None]] = []
        self._last_save_ts: float = 0.0
        self._load()

    def register_revoke_callback(self, cb: Callable[[str], None]) -> None:
        with self._lock:
            self._on_revoke_callbacks.append(cb)

    def _compute_session_mac(self, dev: DeviceRecord) -> str:
        msg = f"carddeck-dev-session-v2:{dev.device_id}:{dev.token_hash}".encode("utf-8")
        return hmac.new(self._session_secret, msg, hashlib.sha256).hexdigest()

    def _load(self) -> None:
        if self._path is None or not self._path.exists():
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            items = raw.get("devices", []) if isinstance(raw, dict) else []
            if not isinstance(items, list):
                return
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                did = str(entry.get("device_id", "")).strip()
                thash = str(entry.get("token_hash", "")).strip()
                if not did or len(thash) != 64:
                    continue
                profile = str(entry.get("profile", "pocket")).strip().lower()
                if profile not in VALID_PROFILES:
                    profile = "pocket"
                dtype = str(entry.get("device_type", "smartphone")).strip().lower()
                if dtype not in VALID_DEVICE_TYPES:
                    dtype = "smartphone"
                perms_raw = entry.get("permissions", {})
                perms = {
                    "control": bool(perms_raw.get("control", True)) if isinstance(perms_raw, dict) else True,
                    "remote_input": bool(perms_raw.get("remote_input", False)) if isinstance(perms_raw, dict) else False,
                }
                prefs = _default_prefs(profile)
                if isinstance(entry.get("prefs"), dict):
                    prefs.update(entry["prefs"])
                self._devices[did] = DeviceRecord(
                    device_id=did,
                    name=str(entry.get("name", did)).strip()[:48] or did,
                    device_type=dtype,
                    profile=profile,
                    token_hash=thash,
                    permissions=perms,
                    prefs=prefs,
                    revoked=bool(entry.get("revoked", False)),
                    created_at=int(entry.get("created_at", 0) or 0),
                    last_seen=int(entry.get("last_seen", 0) or 0),
                    last_ip=str(entry.get("last_ip", "")).strip()[:64],
                )
        except Exception as exc:
            logger.warning("Could not load device registry (%s): %s", self._path, exc)

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            payload = {
                "version": 1,
                "devices": [d.to_storage_dict() for d in self._devices.values()],
            }
            self._path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
            self._last_save_ts = time.monotonic()
        except Exception as exc:
            logger.warning("Could not save device registry (%s): %s", self._path, exc)

    def _prune_pins(self) -> None:
        now = time.monotonic()
        expired = [k for k, v in self._pending_pins.items() if now >= v.expires_at]
        for k in expired:
            del self._pending_pins[k]

    def create_pairing_pin(
        self,
        allow_remote: bool = False,
        profile: str = "pocket",
        label_hint: str = "",
        ttl_s: float = PAIR_PIN_TTL_S,
    ) -> Dict[str, Any]:
        prof = profile.strip().lower() if profile in VALID_PROFILES else "pocket"
        with self._lock:
            self._prune_pins()
            pin = ""
            for _ in range(16):
                cand = f"{secrets.randbelow(1000000):06d}"
                if cand not in self._pending_pins:
                    pin = cand
                    break
            if not pin:
                pin = f"{secrets.randbelow(1000000):06d}"
            ttl = max(30.0, min(600.0, float(ttl_s)))
            self._pending_pins[pin] = _PendingPairing(
                pin=pin,
                expires_at=time.monotonic() + ttl,
                allow_remote=bool(allow_remote),
                profile=prof,
                label_hint=label_hint.strip()[:48],
            )
            return {
                "pin": pin,
                "expires_in_s": int(ttl),
                "profile": prof,
                "allow_remote": bool(allow_remote),
            }

    def _check_pair_rate(self, client_ip: str) -> bool:
        now = time.monotonic()
        hist = self._pair_attempts.get(client_ip, [])
        hist = [ts for ts in hist if (now - ts) < 60.0]
        if len(hist) >= PAIR_MAX_ATTEMPTS_PER_MIN:
            self._pair_attempts[client_ip] = hist
            return False
        hist.append(now)
        self._pair_attempts[client_ip] = hist
        return True

    def claim_pairing_pin(
        self,
        pin: str,
        name: str,
        device_type: str = "smartphone",
        profile: str = "pocket",
        client_ip: str = "",
    ) -> Tuple[Optional[DeviceRecord], str, str]:
        """Validate single-use pairing PIN and register a new individual device.

        Returns (device_record_or_None, plaintext_token_or_empty, error_msg).
        """
        clean_pin = "".join(ch for ch in str(pin or "") if ch.isdigit())
        with self._lock:
            if not self._check_pair_rate(client_ip or "unknown"):
                return (None, "", "TOO MANY PAIR ATTEMPTS")
            self._prune_pins()
            pending = self._pending_pins.pop(clean_pin, None)
            if pending is None:
                return (None, "", "INVALID OR EXPIRED PIN")

            final_profile = pending.profile if pending.profile in VALID_PROFILES else (
                profile if profile in VALID_PROFILES else "pocket"
            )
            clean_name = (name or pending.label_hint or "CardDeck Pocket").strip()[:48]
            dev, token = self._create_device_locked(
                name=clean_name,
                device_type=device_type,
                profile=final_profile,
                allow_remote=pending.allow_remote,
                client_ip=client_ip,
            )
            logger.info(
                "Paired new device id=%s name='%s' profile=%s remote_input=%s ip=%s",
                dev.device_id,
                dev.name,
                dev.profile,
                dev.permissions.get("remote_input"),
                client_ip,
            )
            return (dev, token, "")

    def provision_device(
        self,
        name: str,
        device_type: str = "smartphone",
        profile: str = "pocket",
        allow_remote: bool = False,
        device_id: str = "",
    ) -> Tuple[DeviceRecord, str]:
        """Directly create (or rotate token for) a device via local trusted provisioning (USB ADB / CLI)."""
        with self._lock:
            return self._create_device_locked(
                name=name,
                device_type=device_type,
                profile=profile,
                allow_remote=allow_remote,
                client_ip="",
                explicit_id=device_id,
            )

    def _create_device_locked(
        self,
        name: str,
        device_type: str,
        profile: str,
        allow_remote: bool,
        client_ip: str,
        explicit_id: str = "",
    ) -> Tuple[DeviceRecord, str]:
        prof = profile.strip().lower() if profile in VALID_PROFILES else "pocket"
        dtype = device_type.strip().lower() if device_type in VALID_DEVICE_TYPES else "smartphone"
        clean_name = (name or "CardDeck Device").strip()[:48]
        token = secrets.token_hex(24)  # 192-bit per-device token
        token_hash = _hash_token(token)
        now_i = int(time.time())

        clean_explicit = "".join(c for c in explicit_id.strip().lower() if c.isalnum() or c in ("-", "_"))[:32]
        if clean_explicit and clean_explicit != LEGACY_STUDIO_DEVICE_ID:
            did = clean_explicit
        else:
            did = f"{prof[:3]}_{secrets.token_hex(4)}"

        existing = self._devices.get(did)
        prefs = dict(existing.prefs) if existing is not None else _default_prefs(prof)
        dev = DeviceRecord(
            device_id=did,
            name=clean_name,
            device_type=dtype,
            profile=prof,
            token_hash=token_hash,
            permissions={
                "control": True,
                "remote_input": bool(allow_remote),
            },
            prefs=prefs,
            revoked=False,
            created_at=existing.created_at if existing is not None and existing.created_at else now_i,
            last_seen=now_i if client_ip else (existing.last_seen if existing is not None else 0),
            last_ip=client_ip or (existing.last_ip if existing is not None else ""),
        )
        self._devices[did] = dev
        self._save()
        return (dev, token)

    def authenticate_token(self, candidate: str, client_ip: str = "") -> Optional[DeviceRecord]:
        if not candidate or len(candidate.strip()) < 16:
            return None
        cand_hash = _hash_token(candidate)
        with self._lock:
            for dev in self._devices.values():
                if dev.revoked:
                    continue
                if hmac.compare_digest(cand_hash, dev.token_hash):
                    self._touch_locked(dev, client_ip)
                    return dev
        return None

    def authenticate_session(self, sid: str, client_ip: str = "") -> Optional[DeviceRecord]:
        if not sid:
            return None
        clean = sid.strip()
        with self._lock:
            for dev in self._devices.values():
                if dev.revoked:
                    continue
                expected = self._compute_session_mac(dev)
                if hmac.compare_digest(clean, expected):
                    self._touch_locked(dev, client_ip)
                    return dev
        return None

    def session_mac_for(self, dev: DeviceRecord) -> str:
        with self._lock:
            return self._compute_session_mac(dev)

    def _touch_locked(self, dev: DeviceRecord, client_ip: str) -> None:
        now_i = int(time.time())
        ip_changed = bool(client_ip and dev.last_ip != client_ip)
        dev.last_seen = now_i
        if client_ip:
            dev.last_ip = client_ip
        if ip_changed or (time.monotonic() - self._last_save_ts) > 60.0:
            self._save()

    def get_device(self, device_id: str) -> Optional[DeviceRecord]:
        with self._lock:
            return self._devices.get(device_id)

    def list_devices(self, include_revoked: bool = False) -> List[Dict[str, Any]]:
        now = time.time()
        with self._lock:
            items = [
                d.to_public_dict(now)
                for d in self._devices.values()
                if include_revoked or not d.revoked
            ]
        items.sort(key=lambda x: (not x["online"], x["name"].lower()))
        return items

    def set_permissions(
        self,
        device_id: str,
        control: Optional[bool] = None,
        remote_input: Optional[bool] = None,
    ) -> Optional[DeviceRecord]:
        revoke_remote = False
        with self._lock:
            dev = self._devices.get(device_id)
            if dev is None:
                return None
            if control is not None:
                dev.permissions["control"] = bool(control)
            if remote_input is not None:
                prev = bool(dev.permissions.get("remote_input", False))
                dev.permissions["remote_input"] = bool(remote_input)
                if prev and not dev.permissions["remote_input"]:
                    revoke_remote = True
            self._save()
            callbacks = list(self._on_revoke_callbacks) if revoke_remote else []

        for cb in callbacks:
            try:
                cb(device_id)
            except Exception as exc:
                logger.warning("Revoke callback error for %s: %s", device_id, exc)
        return dev

    def update_prefs(self, device_id: str, patch: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        with self._lock:
            dev = self._devices.get(device_id)
            if dev is None or dev.revoked:
                return None
            if "theme" in patch and str(patch["theme"]).strip().lower() in VALID_THEMES:
                dev.prefs["theme"] = str(patch["theme"]).strip().lower()
            if "accent" in patch and str(patch["accent"]).strip().lower() in VALID_ACCENTS:
                dev.prefs["accent"] = str(patch["accent"]).strip().lower()
            if "immersive" in patch and isinstance(patch["immersive"], bool):
                dev.prefs["immersive"] = patch["immersive"]
            if "keep_screen_on" in patch and isinstance(patch["keep_screen_on"], bool):
                dev.prefs["keep_screen_on"] = patch["keep_screen_on"]
            if "orientation" in patch and str(patch["orientation"]).strip().lower() in VALID_ORIENTATIONS:
                dev.prefs["orientation"] = str(patch["orientation"]).strip().lower()
            if "natural_scroll" in patch and isinstance(patch["natural_scroll"], bool):
                dev.prefs["natural_scroll"] = patch["natural_scroll"]
            if "sensitivity" in patch and isinstance(patch["sensitivity"], (int, float)) and not isinstance(patch["sensitivity"], bool):
                sens = float(patch["sensitivity"])
                dev.prefs["sensitivity"] = round(max(0.4, min(3.5, sens)), 2)
            if "name" in patch and isinstance(patch["name"], str) and patch["name"].strip():
                dev.name = patch["name"].strip()[:48]
            self._save()
            return dict(dev.prefs)

    def revoke_device(self, device_id: str) -> bool:
        with self._lock:
            dev = self._devices.get(device_id)
            if dev is None:
                return False
            dev.revoked = True
            dev.permissions["control"] = False
            dev.permissions["remote_input"] = False
            self._save()
            callbacks = list(self._on_revoke_callbacks)

        logger.info("Revoked device id=%s name='%s'", dev.device_id, dev.name)
        for cb in callbacks:
            try:
                cb(device_id)
            except Exception as exc:
                logger.warning("Revoke callback error for %s: %s", device_id, exc)
        return True
