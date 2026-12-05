"""Linux Mouse Bridge capture scaffold (Pop!_OS 24.04 — Wayland & X11).

Prepared architecture only — NOT implemented or validated on physical Linux hardware.

Platform design notes for future implementation:
- X11: supports global pointer grab (XGrabPointer) and cursor warping (XWarpPointer).
- Wayland (COSMIC / GNOME / KDE): global pointer capture and arbitrary cursor warping
  are intentionally restricted by compositor security boundaries. A future Linux backend
  must use sanctioned compositor protocols (such as xdg-desktop-portal InputCapture /
  RemoteDesktop or libei) rather than bypassing Wayland security.
"""

from __future__ import annotations

import logging
from typing import Any

from ..base import MouseCaptureBackend

logger = logging.getLogger("carddeck.linux.mouse")


class LinuxMouseCaptureBackend(MouseCaptureBackend):
    """Honest scaffold reporting unavailable until real Linux X11/Wayland support is built."""

    def __init__(self, display_server: str = "unknown") -> None:
        self._display_server = display_server

    @property
    def available(self) -> bool:
        return False

    def start(
        self,
        on_toggle: Any,
        on_emergency_release: Any,
        on_move_delta: Any,
        on_button: Any,
    ) -> bool:
        logger.info(
            "Linux Mouse Bridge capture backend not yet implemented (display=%s).",
            self._display_server,
        )
        return False
