"""CLI entry point for CardDeck Companion service with single-instance lock & rotating logs."""

from __future__ import annotations

import argparse
import ctypes
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Optional

from . import __version__
from .remote_display import DEFAULT_HTTP_PORT, DEFAULT_VOL_STEP
from .service import CompanionService

LOG_MAX_BYTES = 1 * 1024 * 1024  # 1 MB per file
LOG_BACKUP_COUNT = 3             # up to 4 MB total


class SingleInstanceLock:
    """Cross-platform single-instance guard (Win32 named mutex on Windows, flock on Linux)."""

    def __init__(self, lock_dir: Path, name: str = "CardDeckCompanion") -> None:
        self._lock_dir = lock_dir
        self._name = name
        self._pid_file = lock_dir / "companion.pid"
        self._win_handle: Optional[int] = None
        self._posix_fd: Optional[Any] = None

    def acquire(self) -> bool:
        self._lock_dir.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            kernel32 = ctypes.windll.kernel32
            mutex_name = f"Local\\{self._name}_SingleInstance"
            handle = kernel32.CreateMutexW(None, False, mutex_name)
            if not handle:
                return False
            err = kernel32.GetLastError()
            if err == 183:  # ERROR_ALREADY_EXISTS
                kernel32.CloseHandle(handle)
                return False
            self._win_handle = int(handle)
        else:
            import fcntl

            lock_path = self._lock_dir / "companion.lock"
            fp = open(lock_path, "w", encoding="utf-8")
            try:
                fcntl.flock(fp.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                fp.close()
                return False
            self._posix_fd = fp

        try:
            self._pid_file.write_text(f"{os.getpid()}\n", encoding="utf-8")
        except OSError:
            pass
        return True

    def release(self) -> None:
        try:
            if self._pid_file.exists():
                self._pid_file.unlink()
        except OSError:
            pass

        if self._win_handle is not None:
            try:
                ctypes.windll.kernel32.CloseHandle(self._win_handle)
            except Exception:
                pass
            self._win_handle = None

        if self._posix_fd is not None:
            try:
                self._posix_fd.close()
            except Exception:
                pass
            self._posix_fd = None


def _default_log_path() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "CardDeck" / "logs"
    else:
        xdg = os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state"))
        base = Path(xdg) / "carddeck" / "logs"
    return base / "companion.log"


def _setup_logging(log_file: Optional[Path], verbose: bool) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    fmt = logging.Formatter(
        fmt="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    root = logging.getLogger()
    root.setLevel(level)
    root.handlers.clear()

    # Console handler only when a real stdout stream exists (safe under pythonw.exe)
    if sys.stdout is not None and not getattr(sys.stdout, "closed", False):
        console = logging.StreamHandler(sys.stdout)
        console.setLevel(level)
        console.setFormatter(fmt)
        root.addHandler(console)

    if log_file is not None:
        try:
            log_file.parent.mkdir(parents=True, exist_ok=True)
            rotating = RotatingFileHandler(
                filename=str(log_file),
                maxBytes=LOG_MAX_BYTES,
                backupCount=LOG_BACKUP_COUNT,
                encoding="utf-8",
            )
            rotating.setLevel(level)
            rotating.setFormatter(fmt)
            root.addHandler(rotating)
        except OSError:
            pass

    logging.getLogger("comtypes").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)


def main() -> None:
    parser = argparse.ArgumentParser(description="CardDeck Cross-Platform Companion Service")
    parser.add_argument("--port", default="", help="Explicit COM/tty port (default: auto-detect CardDeck CDC)")
    parser.add_argument("--config-dir", default="", help="Path to CardDeck config directory")
    parser.add_argument("--http-port", type=int, default=DEFAULT_HTTP_PORT, help="Remote Display HTTP port (default: 47321)")
    parser.add_argument("--vol-step", type=int, default=DEFAULT_VOL_STEP, help="Default volume step percent (default: 5)")
    parser.add_argument("--no-remote-display", action="store_true", help="Disable embedded Remote Display HTTP server")
    parser.add_argument("--no-ble", "--disable-bluetooth", dest="no_ble", action="store_true", help="Completely disable Bluetooth GATT transport")
    parser.add_argument("--no-cardputer", action="store_true", help="Run purely for Remote Display without USB/BLE Cardputer transport")
    parser.add_argument("--enable-mouse-bridge", action="store_true", help="Enable optional Mouse Bridge (default: disabled unless enabled in config/mouse_bridge.json)")
    parser.add_argument("--disable-pocket-remote", action="store_true", help="Disable Pocket Remote touchpad/keyboard input server globally")
    parser.add_argument("--log-file", default="", help="Path to rotating log file (default: per-user CardDeck logs dir)")
    parser.add_argument("--no-log-file", action="store_true", help="Disable file logging")
    parser.add_argument("--allow-multiple", action="store_true", help="Bypass single-instance lock (for isolated tests)")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    log_path = None if args.no_log_file else (Path(args.log_file) if args.log_file else _default_log_path())
    _setup_logging(log_path, args.verbose)
    logger = logging.getLogger("carddeck")

    config_dir = Path(args.config_dir) if args.config_dir else (Path(__file__).resolve().parents[2] / "config")
    lock_dir = log_path.parent if log_path is not None else config_dir

    instance_lock: Optional[SingleInstanceLock] = None
    if not args.allow_multiple:
        instance_lock = SingleInstanceLock(lock_dir)
        if not instance_lock.acquire():
            logger.info("Another CardDeck Companion instance is already running. Exiting cleanly.")
            sys.exit(0)

    try:
        logger.info("CardDeck Companion v%s (pid=%d)", __version__, os.getpid())
        service = CompanionService(
            explicit_port=args.port,
            config_dir=config_dir,
            http_port=args.http_port,
            enable_remote_display=not args.no_remote_display,
            enable_bluetooth=not args.no_ble,
            enable_cardputer=not args.no_cardputer,
            vol_step=args.vol_step,
            enable_mouse_bridge=args.enable_mouse_bridge,
            disable_pocket_remote=args.disable_pocket_remote,
        )
        service.run()
    finally:
        if instance_lock is not None:
            instance_lock.release()


if __name__ == "__main__":
    main()
