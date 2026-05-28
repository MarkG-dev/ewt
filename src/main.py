"""Main entry point.

Selects the runtime mode based on env var EWT_MODE:
    archive — just capture emails to DB and Telegram (Phase 1)
    shadow  — full pipeline against Tradovate demo (Phase 4)
    live    — full pipeline against Tradovate live (Phase 5)

Each mode is implemented in src/modes/.
"""
from __future__ import annotations

import asyncio
import os
import sys

import structlog
from dotenv import load_dotenv

logger = structlog.get_logger(__name__)


def configure_logging() -> None:
    structlog.configure(
        processors=[
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.processors.StackInfoRenderer(),
            structlog.dev.ConsoleRenderer(),
        ],
    )


async def run() -> None:
    load_dotenv(override=True)
    configure_logging()

    mode = os.environ.get("EWT_MODE", "archive")
    logger.info("startup", mode=mode)

    if mode == "archive":
        from src.modes.archive import run_archive
        await run_archive()
    elif mode == "shadow":
        from src.modes.shadow import run_shadow
        await run_shadow()
    elif mode == "live":
        from src.modes.live import run_live
        await run_live()
    else:
        logger.error("unknown_mode", mode=mode)
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(run())
