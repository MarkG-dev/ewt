"""Gmail IMAP IDLE listener.

Maintains a persistent IMAP connection to Gmail, listens for new messages
in real time via the IDLE extension, and hands them off to a handler.

Notes:
    - Use a Gmail app password (https://myaccount.google.com/apppasswords),
      not the main account password.
    - aioimaplib supports IDLE natively.
    - This is the longest-running process in the system. It must:
        * Recover from disconnects automatically
        * Handle Gmail's 29-minute IDLE timeout (re-IDLE before expiry)
        * Deduplicate messages by Message-ID header
"""
from __future__ import annotations

import asyncio
import os
from collections.abc import Callable, Coroutine
from typing import Any

import structlog
from aioimaplib import aioimaplib

from src.ingest.email_normalizer import NormalizedEmail, normalize_email

logger = structlog.get_logger(__name__)

# Gmail times out IDLE after 29 minutes. We restart IDLE every 25.
IDLE_TIMEOUT_SECONDS = 25 * 60


class ImapListener:
    """Listens for new messages on a Gmail mailbox and dispatches them."""

    def __init__(
        self,
        host: str,
        port: int,
        user: str,
        password: str,
        folder: str,
        handler: Callable[[NormalizedEmail], Coroutine[Any, Any, None]],
        sender_domain_filter: str | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.user = user
        self.password = password
        self.folder = folder
        self.handler = handler
        self.sender_domain_filter = sender_domain_filter
        self._stopped = False

    async def start(self) -> None:
        """Run the listener loop. Reconnects on disconnect indefinitely."""
        log = logger.bind(user=self.user, folder=self.folder)
        log.info("imap.listener.starting")
        while not self._stopped:
            try:
                await self._connect_and_listen()
            except Exception as e:
                log.exception("imap.listener.error", error=str(e))
                await asyncio.sleep(5)  # backoff before reconnect

    def stop(self) -> None:
        self._stopped = True

    async def _connect_and_listen(self) -> None:
        log = logger.bind(user=self.user)
        client = aioimaplib.IMAP4_SSL(host=self.host, port=self.port)
        await client.wait_hello_from_server()
        await client.login(self.user, self.password)
        await client.select(self.folder)
        log.info("imap.connected")

        # Process unread messages already in the box (catch-up after downtime)
        await self._process_unread(client)

        while not self._stopped:
            log.debug("imap.idle.start")
            idle_task = await client.idle_start(timeout=IDLE_TIMEOUT_SECONDS)
            await client.wait_server_push()
            client.idle_done()
            await asyncio.wait_for(idle_task, timeout=10)
            log.debug("imap.idle.done")

            # IDLE was interrupted; check for new messages
            await self._process_unread(client)

    async def _process_unread(self, client: aioimaplib.IMAP4_SSL) -> None:
        """Fetch and process all UNSEEN messages."""
        log = logger.bind(user=self.user)
        result, data = await client.search("UNSEEN")
        if result != "OK":
            log.warning("imap.search.failed", result=result)
            return

        message_ids = data[0].split() if data and data[0] else []
        if not message_ids:
            return

        log.info("imap.unread.found", count=len(message_ids))
        for msg_id in message_ids:
            try:
                await self._fetch_and_dispatch(client, msg_id)
            except Exception as e:
                log.exception("imap.fetch.error", msg_id=msg_id, error=str(e))

    async def _fetch_and_dispatch(
        self, client: aioimaplib.IMAP4_SSL, msg_id: bytes
    ) -> None:
        log = logger.bind(msg_id=msg_id.decode())
        # RFC822 fetches the entire raw message
        result, data = await client.fetch(msg_id.decode(), "(RFC822)")
        if result != "OK" or not data:
            log.warning("imap.fetch.failed", result=result)
            return

        # aioimaplib returns the RFC822 body as a `bytearray` at index 1 of
        # the response list, sandwiched between protocol metadata (e.g.
        # `b'5 FETCH (RFC822 {12216}'`) and trailing markers (`b')'`,
        # `b'Success'`). We accept both bytes and bytearray, and take the
        # longest such chunk — the protocol metadata is always small.
        raw_bytes: bytes | None = None
        candidates = [c for c in data if isinstance(c, (bytes, bytearray))]
        if candidates:
            chosen = max(candidates, key=len)
            raw_bytes = bytes(chosen) if isinstance(chosen, bytearray) else chosen

        if raw_bytes is None:
            log.warning("imap.fetch.no_body")
            return

        normalized = normalize_email(raw_bytes)

        # Sender filter
        if self.sender_domain_filter:
            if self.sender_domain_filter not in normalized.from_address.lower():
                log.debug(
                    "imap.fetch.filtered_sender",
                    from_address=normalized.from_address,
                )
                # Mark as read so we don't reprocess
                await client.store(msg_id.decode(), "+FLAGS", "\\Seen")
                return

        await self.handler(normalized)
        await client.store(msg_id.decode(), "+FLAGS", "\\Seen")
        log.info("imap.message.dispatched", from_address=normalized.from_address)


def build_listener_from_env(
    handler: Callable[[NormalizedEmail], Coroutine[Any, Any, None]],
) -> ImapListener:
    """Construct an ImapListener from environment variables."""
    return ImapListener(
        host=os.environ["IMAP_HOST"],
        port=int(os.environ["IMAP_PORT"]),
        user=os.environ["IMAP_USER"],
        password=os.environ["IMAP_PASSWORD"],
        folder=os.environ.get("IMAP_FOLDER", "INBOX"),
        handler=handler,
        sender_domain_filter=os.environ.get("ALERT_SENDER_DOMAIN"),
    )
