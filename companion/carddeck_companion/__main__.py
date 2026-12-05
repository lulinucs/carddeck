"""CLI entry point for CardDeck Companion service."""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from . import __version__
from .remote_display import DEFAULT_HTTP_PORT
from .service import CompanionService


def main() -> None:
    parser = argparse.ArgumentParser(description="CardDeck Cross-Platform Companion Service")
    parser.add_argument("--port", default="", help="Explicit COM/tty port (default: auto-detect CardDeck CDC)")
    parser.add_argument("--config-dir", default="", help="Path to CardDeck config directory")
    parser.add_argument("--http-port", type=int, default=DEFAULT_HTTP_PORT, help="Remote Display HTTP port (default: 47321)")
    parser.add_argument("--no-remote-display", action="store_true", help="Disable embedded Remote Display HTTP server")
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logging.getLogger("comtypes").setLevel(logging.WARNING)
    logging.getLogger("asyncio").setLevel(logging.WARNING)

    logging.getLogger("carddeck").info("CardDeck Companion v%s", __version__)
    config_dir = Path(args.config_dir) if args.config_dir else None
    service = CompanionService(
        explicit_port=args.port,
        config_dir=config_dir,
        http_port=args.http_port,
        enable_remote_display=not args.no_remote_display,
    )
    service.run()


if __name__ == "__main__":
    main()
