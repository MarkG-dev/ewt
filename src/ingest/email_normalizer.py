"""Email parsing and normalization.

Converts raw RFC822 message bytes into a clean NormalizedEmail with:
    - Plain text body (HTML stripped if needed)
    - Sender, subject, message-id
    - Stable content hash for idempotency
"""
from __future__ import annotations

import email
import hashlib
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import Message

from bs4 import BeautifulSoup


@dataclass(frozen=True)
class NormalizedEmail:
    """A cleaned-up email ready for the parser."""

    message_id: str
    from_address: str
    subject: str
    body_text: str
    received_at: datetime
    content_hash: str  # for idempotency

    @property
    def short_id(self) -> str:
        """First 12 chars of content hash, for logging."""
        return self.content_hash[:12]


def normalize_email(raw_bytes: bytes) -> NormalizedEmail:
    """Parse raw RFC822 bytes into a NormalizedEmail."""
    msg: Message = email.message_from_bytes(raw_bytes)

    message_id = msg.get("Message-ID", "").strip("<>")
    from_address = _extract_address(msg.get("From", ""))
    subject = msg.get("Subject", "").strip()

    # Try to parse Date header; fall back to now
    date_header = msg.get("Date")
    if date_header:
        try:
            received_at = email.utils.parsedate_to_datetime(date_header)
        except (TypeError, ValueError):
            received_at = datetime.now(UTC)
    else:
        received_at = datetime.now(UTC)

    body_text = _extract_text_body(msg)

    # Content hash: subject + body. Message-ID is unreliable across mirrors.
    content_hash = hashlib.sha256(
        f"{subject}\n{body_text}".encode()
    ).hexdigest()

    return NormalizedEmail(
        message_id=message_id,
        from_address=from_address,
        subject=subject,
        body_text=body_text,
        received_at=received_at,
        content_hash=content_hash,
    )


def _extract_address(from_header: str) -> str:
    """Extract just the email address from a From header."""
    parsed = email.utils.parseaddr(from_header)
    return parsed[1].lower()


def _extract_text_body(msg: Message) -> str:
    """Pull a plain-text body out of an email, stripping HTML if needed.

    Strategy:
        1. Prefer text/plain parts.
        2. Fall back to text/html parts, stripped via BeautifulSoup.
        3. Concatenate if multipart.
    """
    text_parts: list[str] = []
    html_parts: list[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            ctype = part.get_content_type()
            if ctype == "text/plain":
                payload = _decode_part(part)
                if payload:
                    text_parts.append(payload)
            elif ctype == "text/html":
                payload = _decode_part(part)
                if payload:
                    html_parts.append(payload)
    else:
        payload = _decode_part(msg)
        ctype = msg.get_content_type()
        if payload:
            if ctype == "text/html":
                html_parts.append(payload)
            else:
                text_parts.append(payload)

    if text_parts:
        return "\n\n".join(text_parts).strip()

    if html_parts:
        soup = BeautifulSoup("\n\n".join(html_parts), "html.parser")
        # Drop script and style tags
        for tag in soup(["script", "style"]):
            tag.decompose()
        return soup.get_text(separator="\n").strip()

    return ""


def _decode_part(part: Message) -> str | None:
    """Decode a single message part to a string."""
    try:
        raw = part.get_payload(decode=True)
        if raw is None:
            return None
        charset = part.get_content_charset() or "utf-8"
        return raw.decode(charset, errors="replace")
    except Exception:
        return None
