"""Platform backend factory with automatic OS detection."""

from __future__ import annotations

import logging
import sys
from pathlib import Path

from .base import PlatformBackend

logger = logging.getLogger("carddeck.backend")


def detect_platform_name(platform_id: str | None = None) -> str:
    plat = (platform_id or sys.platform).lower()
    if plat.startswith("win"):
        return "windows"
    if plat.startswith("linux"):
        return "linux"
    return plat


def create_backend(config_dir: Path, platform_id: str | None = None) -> PlatformBackend:
    """Instantiate the appropriate OS backend automatically."""
    os_name = detect_platform_name(platform_id)

    if os_name == "windows":
        from .windows import WindowsBackend

        backend: PlatformBackend = WindowsBackend(config_dir)
    elif os_name == "linux":
        from .linux import LinuxBackend

        backend = LinuxBackend(config_dir)
    else:
        raise RuntimeError(f"Unsupported platform for CardDeck Companion: {os_name}")

    caps = backend.capabilities
    logger.info(
        "Platform backend loaded: os=%s display=%s audio=%s media=%s macros=%s telemetry=%s",
        caps.os_name,
        caps.display_server,
        caps.audio_mixer,
        caps.media_info,
        caps.macros,
        caps.telemetry,
    )
    return backend
