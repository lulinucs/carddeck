"""Linux Remote Input backend scaffold for CardDeck Pocket Remote (NOT validated on real Linux).

Planned implementation for Pop!_OS 24.04 (COSMIC / Wayland) & X11:
- Wayland (COSMIC / GNOME / KDE): xdg-desktop-portal RemoteDesktop + libei / EIS synthetic input.
- X11 fallback: XTest extension (XTestFakeRelativeMotionEvent / XTestFakeButtonEvent / XTestFakeKeyEvent).
- Alternative low-level path: /dev/uinput (requires explicit user uinput group permission, never root).
"""

from __future__ import annotations

from ..base import RemoteInputBackend


class LinuxRemoteInputBackend(RemoteInputBackend):
    """Safe no-op scaffold until validated on real Linux hardware."""

    @property
    def available(self) -> bool:
        return False
