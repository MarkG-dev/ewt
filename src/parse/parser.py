"""Alert parser.

Calls Claude with the system prompt and structured output schema,
returns a TradeIntent. Includes retry logic for transient API errors.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import structlog
from anthropic import AsyncAnthropic
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from src.parse.schema import TradeIntent

logger = structlog.get_logger(__name__)

PROMPTS_DIR = Path(__file__).parent / "prompts"
SYSTEM_PROMPT_PATH = PROMPTS_DIR / "system.md"


def load_system_prompt() -> str:
    """Load the parser system prompt from disk.

    Loaded fresh each call so prompt iteration doesn't require a restart
    during development. In production this should be cached.
    """
    return SYSTEM_PROMPT_PATH.read_text()


# JSON Schema for the TradeIntent — derived from the Pydantic model but
# expressed as a tool schema for Claude. Using the tool_use mechanism is
# currently the most reliable way to get structured output from Claude.
TRADE_INTENT_TOOL = {
    "name": "emit_trade_intent",
    "description": (
        "Emit the structured trade intent extracted from the alert. "
        "Call this exactly once per alert. Set fields to null when "
        "the information is not present in the alert text."
    ),
    "input_schema": TradeIntent.model_json_schema(),
}


class ParserError(Exception):
    """Raised when the parser cannot produce a valid TradeIntent."""


class Parser:
    """Wraps Claude API call to produce TradeIntent from an alert."""

    def __init__(
        self,
        client: AsyncAnthropic,
        model: str = "claude-sonnet-4-6",
        max_tokens: int = 2048,
    ) -> None:
        self.client = client
        self.model = model
        self.max_tokens = max_tokens

    @retry(
        stop=stop_after_attempt(3),
        wait=wait_exponential(multiplier=1, min=1, max=10),
        retry=retry_if_exception_type(ParserError),
        reraise=True,
    )
    async def parse(self, alert_text: str, subject: str | None = None) -> TradeIntent:
        """Parse one alert into a TradeIntent.

        Args:
            alert_text: The body of the alert email (plain text, HTML stripped).
            subject: Optional email subject line for additional context.

        Returns:
            A validated TradeIntent.

        Raises:
            ParserError: If Claude does not call the tool, or the tool call
                does not validate as a TradeIntent.
        """
        system = load_system_prompt()

        user_message = self._format_user_message(alert_text, subject)

        log = logger.bind(model=self.model, alert_length=len(alert_text))
        log.debug("parser.invoke")

        response = await self.client.messages.create(
            model=self.model,
            max_tokens=self.max_tokens,
            system=system,
            tools=[TRADE_INTENT_TOOL],
            tool_choice={"type": "tool", "name": "emit_trade_intent"},
            messages=[{"role": "user", "content": user_message}],
        )

        intent = self._extract_tool_call(response)
        log.info("parser.parsed", action=intent.action, confidence=intent.confidence)
        return intent

    def _format_user_message(self, alert_text: str, subject: str | None) -> str:
        parts = []
        if subject:
            parts.append(f"Subject: {subject}")
        parts.append(f"Body:\n{alert_text}")
        return "\n\n".join(parts)

    def _extract_tool_call(self, response: Any) -> TradeIntent:
        """Pull the tool_use block out of the response and validate it."""
        for block in response.content:
            if block.type == "tool_use" and block.name == "emit_trade_intent":
                try:
                    return TradeIntent.model_validate(block.input)
                except Exception as e:
                    raise ParserError(
                        f"Tool call did not validate as TradeIntent: {e}\n"
                        f"Raw input: {json.dumps(block.input, indent=2)}"
                    ) from e

        raise ParserError(
            "Claude did not call the emit_trade_intent tool. "
            f"Response blocks: {[b.type for b in response.content]}"
        )
