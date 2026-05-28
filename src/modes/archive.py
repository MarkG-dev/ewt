"""Archive mode (Phase 1).

Captures every EWT email to the alerts table. Pings Telegram on each
archived alert if Telegram is configured (optional).

This is what runs FIRST, the day after EWT subscription begins. Run it
continuously (laptop / Fly.io / Render) until we have ~80-200 alerts as a
real corpus.

Pipeline (per alert):
    IMAP IDLE → normalize → archive (with source='email', deduped by hash)
                          → Telegram ping (if configured)
"""
from __future__ import annotations

import structlog

from src.ingest.archiver import archive_email
from src.ingest.email_normalizer import NormalizedEmail
from src.ingest.imap_listener import build_listener_from_env
from src.observe.telegram import build_notifier_from_env
from src.state.db import create_all

logger = structlog.get_logger(__name__)


async def run_archive() -> None:
    """Long-running archive loop. Reconnects on disconnect indefinitely."""
    log = logger.bind(mode="archive")

    # Idempotent — safe to call every startup.
    await create_all()
    log.info("archive.db_ready")

    notifier = build_notifier_from_env()
    log.info("archive.telegram", enabled=notifier is not None)

    async def handle(email: NormalizedEmail) -> None:
        h = log.bind(short_id=email.short_id)
        alert_id = await archive_email(email, source="email")
        if alert_id is None:
            h.info("archive.duplicate.skipped")
            return
        h.info("archive.stored", alert_id=alert_id, subject=email.subject[:80])
        if notifier is not None:
            try:
                await notifier.alert_received(email.subject, email.body_text)
            except Exception as e:
                h.exception("archive.notify_failed", error=str(e))

    listener = build_listener_from_env(handle)
    if notifier is not None:
        try:
            await notifier.send("🟢 Archive mode started — listening for EWT alerts")
        except Exception as e:
            log.exception("archive.startup_ping_failed", error=str(e))

    log.info("archive.listener.starting")
    await listener.start()  # blocks forever, reconnects on disconnect
