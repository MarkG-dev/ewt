"""Database models.

Schema mirrors the build spec §6. Key tables:
    alerts     — every email received, raw and parsed
    positions  — open and historical positions
    orders     — every order placed at the broker
    events     — append-only audit log
    config     — runtime config (kill_switch, limits)
"""
from __future__ import annotations

from datetime import UTC, datetime
from enum import Enum

from sqlalchemy import (
    JSON,
    BigInteger,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


def utcnow() -> datetime:
    return datetime.now(UTC)


class AlertActionTaken(str, Enum):
    NONE = "none"            # parsed but no execution attempted (info, or kill switch)
    EXECUTED = "executed"    # order placed at broker
    REJECTED = "rejected"    # risk engine rejected
    DEFERRED = "deferred"    # waiting on conditions
    ERROR = "error"          # exception during processing


class Alert(Base):
    """Every email received, regardless of whether actionable."""

    __tablename__ = "alerts"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    content_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    # Channel the alert arrived on. Per build-spec §3.1/§6:
    #   'email'    — Gmail IMAP IDLE
    #   'pushover' — Pushover Open Client WSS (deferred)
    #   'scrape'   — Historical backfill (Phase 1.5)
    source: Mapped[str] = mapped_column(String(16), default="email", index=True)
    message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    from_address: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(512))
    raw_body: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )

    # Parser output (populated by parse worker)
    parsed_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    parser_confidence: Mapped[float | None] = mapped_column(Float, nullable=True)
    parser_action: Mapped[str | None] = mapped_column(String(16), nullable=True)
    parser_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    action_taken: Mapped[str] = mapped_column(
        String(16), default=AlertActionTaken.NONE.value
    )
    action_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    position: Mapped["Position | None"] = relationship(
        back_populates="origin_alert", uselist=False
    )


class PositionStatus(str, Enum):
    OPEN = "open"
    CLOSED = "closed"
    PARTIAL = "partial"


class Position(Base):
    """An open or historical position."""

    __tablename__ = "positions"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    origin_alert_id: Mapped[int] = mapped_column(
        ForeignKey("alerts.id"), unique=True
    )
    instrument: Mapped[str] = mapped_column(String(8))
    side: Mapped[str] = mapped_column(String(8))
    contracts: Mapped[int] = mapped_column(Integer)
    original_contracts: Mapped[int] = mapped_column(Integer)
    entry_price: Mapped[float] = mapped_column(Float)
    current_stop: Mapped[float | None] = mapped_column(Float, nullable=True)
    current_target: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str] = mapped_column(String(16), default=PositionStatus.OPEN.value)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    closed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    realized_pnl: Mapped[float] = mapped_column(Float, default=0.0)

    origin_alert: Mapped[Alert] = relationship(back_populates="position")
    orders: Mapped[list["Order"]] = relationship(back_populates="position")


class OrderType(str, Enum):
    ENTRY = "entry"
    STOP = "stop"
    TARGET = "target"
    EXIT = "exit"


class OrderStatus(str, Enum):
    PENDING = "pending"
    WORKING = "working"
    FILLED = "filled"
    CANCELLED = "cancelled"
    REJECTED = "rejected"


class Order(Base):
    """An order placed at the broker."""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    position_id: Mapped[int] = mapped_column(ForeignKey("positions.id"))
    tradovate_order_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    type: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16), default=OrderStatus.PENDING.value)
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    contracts: Mapped[int] = mapped_column(Integer)
    placed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow
    )
    filled_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    fill_price: Mapped[float | None] = mapped_column(Float, nullable=True)

    position: Mapped[Position] = relationship(back_populates="orders")


class Event(Base):
    """Append-only audit log."""

    __tablename__ = "events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, index=True
    )


class Config(Base):
    """Runtime configuration; updatable without restart."""

    __tablename__ = "config"
    __table_args__ = (UniqueConstraint("key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    key: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )
