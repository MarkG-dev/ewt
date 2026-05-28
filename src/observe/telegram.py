"""Telegram notification client.

Sends formatted notifications to a configured Telegram chat for:
    - Every alert received
    - Every parsed result (action + confidence)
    - Every order placed
    - Every fill
    - Every error
    - Daily P&L summary

Goal: complete observability. You should be able to follow the bot's
behavior in real time on your phone without opening a dashboard.
"""
from __future__ import annotations

import os
from typing import Any

import structlog
from telegram import Bot
from telegram.constants import ParseMode

logger = structlog.get_logger(__name__)


class Notifier:
    """Wraps a Telegram bot for sending notifications."""

    def __init__(self, bot_token: str, chat_id: str) -> None:
        self.bot = Bot(token=bot_token)
        self.chat_id = chat_id

    async def send(self, text: str, *, silent: bool = False) -> None:
        """Send a markdown-formatted message."""
        try:
            await self.bot.send_message(
                chat_id=self.chat_id,
                text=text,
                parse_mode=ParseMode.MARKDOWN,
                disable_notification=silent,
            )
        except Exception as e:
            logger.exception("telegram.send.error", error=str(e))

    async def alert_received(self, subject: str, body_preview: str) -> None:
        text = (
            "📨 *Alert received*\n"
            f"_{_escape_md(subject)}_\n\n"
            f"{_escape_md(body_preview[:300])}"
        )
        await self.send(text, silent=True)

    async def alert_parsed(
        self,
        action: str,
        confidence: float,
        rationale: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        emoji = {
            "open": "🟢",
            "adjust": "🔧",
            "close": "🔴",
            "info": "📝",
        }.get(action, "❓")
        text = f"{emoji} *Parsed:* `{action}` (conf {confidence:.2f})\n_{_escape_md(rationale)}_"
        if details:
            detail_lines = [f"• {k}: `{v}`" for k, v in details.items() if v is not None]
            if detail_lines:
                text += "\n\n" + "\n".join(detail_lines)
        await self.send(text, silent=(action == "info"))

    async def order_placed(
        self,
        instrument: str,
        side: str,
        contracts: int,
        entry: float,
        stop: float | None,
        target: float | None,
    ) -> None:
        text = (
            f"📤 *Order placed*\n"
            f"`{side.upper()} {contracts} {instrument} @ {entry}`\n"
            f"Stop: `{stop or '—'}` | Target: `{target or '—'}`"
        )
        await self.send(text)

    async def fill(self, instrument: str, side: str, contracts: int, price: float) -> None:
        text = (
            f"✅ *Filled*\n"
            f"`{side.upper()} {contracts} {instrument} @ {price}`"
        )
        await self.send(text)

    async def error(self, where: str, message: str) -> None:
        text = f"🚨 *ERROR* in `{where}`\n{_escape_md(message)}"
        await self.send(text)

    async def kill_switch_triggered(self, reason: str) -> None:
        text = f"🛑 *KILL SWITCH ENGAGED*\n{_escape_md(reason)}\n\nExecution paused."
        await self.send(text)


def _escape_md(text: str) -> str:
    """Escape Telegram markdown special characters."""
    chars = "_*[]()`"
    for c in chars:
        text = text.replace(c, f"\\{c}")
    return text


def build_notifier_from_env() -> Notifier | None:
    """Build a Notifier from env, or return None if creds aren't configured.

    Telegram is optional during early-phase development — we don't want a
    missing token to prevent the archiver from running.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        logger.info("telegram.disabled", reason="missing TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID")
        return None
    return Notifier(bot_token=token, chat_id=chat_id)
