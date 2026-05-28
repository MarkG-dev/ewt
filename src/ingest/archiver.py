"""Archive handler — stores incoming alerts in the database.

The IMAP listener (and later the Pushover listener) hand a NormalizedEmail
to this archiver. The archiver:

  1. Inserts the alert into the `alerts` table with `source='email'`.
  2. Deduplicates via the unique index on `content_hash` — a duplicate
     arrival is logged and dropped.
  3. Returns the row id (or None on dedupe) so downstream notifiers can act.

This is the bottom of the ingest pipeline. Parsing/execution happen later
in separate workers reading from `alerts`.
"""
from __future__ import annotations

import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from src.ingest.email_normalizer import NormalizedEmail
from src.state.db import get_session
from src.state.models import Alert

logger = structlog.get_logger(__name__)


async def archive_email(normalized: NormalizedEmail, source: str = "email") -> int | None:
    """Insert a normalized email as an `alerts` row.

    Args:
        normalized: The parsed email from `email_normalizer.normalize_email`.
        source: Channel of origin — 'email', 'pushover', or 'scrape'.

    Returns:
        The new alert row id, or None if this was a duplicate.
    """
    log = logger.bind(
        short_id=normalized.short_id,
        source=source,
        from_address=normalized.from_address,
    )

    async with get_session() as session:
        # Fast-path dedupe: check first, then insert. The unique index is the
        # real guarantee; this check just avoids a noisy IntegrityError in the
        # logs for the common dup case.
        existing = await session.scalar(
            select(Alert.id).where(Alert.content_hash == normalized.content_hash)
        )
        if existing is not None:
            log.info("archive.duplicate", alert_id=existing)
            return None

        alert = Alert(
            content_hash=normalized.content_hash,
            source=source,
            message_id=normalized.message_id or None,
            from_address=normalized.from_address,
            subject=normalized.subject,
            raw_body=normalized.body_text,
            received_at=normalized.received_at,
        )
        session.add(alert)
        try:
            await session.flush()
        except IntegrityError:
            # Race: another listener archived the same content between our
            # check and insert. Treat as duplicate.
            await session.rollback()
            log.info("archive.duplicate_race")
            return None

        alert_id = alert.id
        log.info(
            "archive.stored",
            alert_id=alert_id,
            subject=normalized.subject[:80],
            body_len=len(normalized.body_text),
        )
        return alert_id
