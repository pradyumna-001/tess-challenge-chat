"""Credit ledger enforcement for chat turns (ADR 008/013, issue #13).

Every chat turn reserves an estimated cost before the provider call and
settles against the provider's real reported usage afterwards:

- ``reserve_for_turn`` locks the account row, refuses the turn when the
  spendable remainder cannot cover the reserve (auditing
  ``credit_cap_reached``), otherwise debits the reserve and audits
  ``credit_reserved``.
- ``settle_turn`` refunds the unused part of the reserve (or charges the
  difference) against real token usage and audits ``credit_settled``.
  Settlement is idempotent per turn: a retry with the same turn key
  returns the recorded settlement instead of charging twice.

Balance semantics match the existing title-generation ledger writes:
``balance_cents`` starts at 0 and decreases as credits are spent, so the
spendable remainder is ``cap_cents + balance_cents``. All amounts are
integer cents; pricing is a flat configured rate per 1k tokens.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import AuditEvent, CreditAccount, CreditLedgerEntry


@dataclass(frozen=True)
class ReserveResult:
    """Outcome of a reserve attempt for one chat turn."""

    ok: bool
    turn_key: str
    reserve_cents: int
    available_cents: int


def available_cents(account: CreditAccount) -> int:
    """Spendable remainder: cap plus the (non-positive) spent balance."""
    return account.cap_cents + account.balance_cents


@dataclass(frozen=True)
class BalanceSnapshot:
    """Credit balance view for the UI (issue #23)."""

    available_cents: int
    spent_cents: int
    cap_cents: int
    currency: str
    cap_reached: bool


async def get_balance(db: AsyncSession, user_id: str) -> BalanceSnapshot:
    """Current balance snapshot; creates the account on first read.

    ``cap_reached`` mirrors the reserve gate: the remainder cannot
    cover the per-turn reserve, so the next turn would be refused.
    """
    account = await _get_account(db, user_id)
    await db.commit()
    available = available_cents(account)
    return BalanceSnapshot(
        available_cents=available,
        spent_cents=-account.balance_cents,
        cap_cents=account.cap_cents,
        currency=account.currency,
        cap_reached=available < settings.CREDIT_RESERVE_CENTS,
    )


def actual_cost_cents(tokens_used: int | None) -> int | None:
    """Price real provider usage in integer cents.

    Returns ``None`` when the provider reported no usage, so the caller
    can apply its unknown-usage policy instead of inventing a number.
    """
    if tokens_used is None:
        return None
    if tokens_used <= 0:
        return 0
    priced = tokens_used * settings.CREDIT_PRICE_CENTS_PER_1K_TOKENS / 1000
    return max(1, math.ceil(priced))


async def _get_account(
    db: AsyncSession, user_id: str, *, for_update: bool = False
) -> CreditAccount:
    """Fetch the user's credit account, creating it lazily on first use.

    Self-registered users (issue #48) have no account until their first
    billable action; creating it here is what lets a brand-new user chat
    without a pre-seeded account. The insert is race-safe: if a
    concurrent first turn created the account first (unique ``user_id``),
    roll back and refetch instead of failing the turn.
    """
    stmt = select(CreditAccount).where(CreditAccount.user_id == user_id)
    if for_update:
        stmt = stmt.with_for_update()
    result = await db.execute(stmt)
    account = result.scalar_one_or_none()
    if account is None:
        account = CreditAccount(
            user_id=user_id,
            balance_cents=0,
            cap_cents=settings.CREDIT_DEFAULT_CAP_CENTS,
        )
        db.add(account)
        try:
            await db.flush()
        except IntegrityError:
            await db.rollback()
            result = await db.execute(stmt)
            account = result.scalar_one()
    return account


async def _entry_by_key(db: AsyncSession, idempotency_key: str) -> CreditLedgerEntry | None:
    result = await db.execute(
        select(CreditLedgerEntry).where(
            CreditLedgerEntry.idempotency_key == idempotency_key
        )
    )
    return result.scalar_one_or_none()


async def reserve_for_turn(
    db: AsyncSession,
    *,
    user_id: str,
    conversation_id: str,
    correlation_id: str,
    turn_key: str,
) -> ReserveResult:
    """Reserve the estimated turn cost, or refuse when the cap is hit.

    Commits before returning so the reservation (and the cap-reached
    audit event) is durable before any provider call is made.
    """
    started = time.perf_counter()
    estimate = settings.CREDIT_RESERVE_CENTS
    account = await _get_account(db, user_id, for_update=True)
    available = available_cents(account)

    reserve_key = f"chat:{turn_key}:reserve"
    if await _entry_by_key(db, reserve_key) is not None:
        # Same turn retried after a successful reserve: already covered,
        # even when that reserve consumed the last available cents.
        await db.commit()
        return ReserveResult(
            ok=True, turn_key=turn_key, reserve_cents=estimate, available_cents=available
        )

    if available < estimate:
        db.add(
            AuditEvent(
                event_name="credit_cap_reached",
                user_id=user_id,
                conversation_id=conversation_id,
                correlation_id=correlation_id,
                status="failed",
                error_code="credit_cap_reached",
                latency_ms=int((time.perf_counter() - started) * 1000),
                error_message=(
                    f"credit cap reached: {available} cents available, "
                    f"{estimate} required to start a turn"
                ),
                event_metadata={
                    "task": "chat_turn",
                    "available_cents": available,
                    "reserve_cents": estimate,
                    "cap_cents": account.cap_cents,
                },
            )
        )
        await db.commit()
        return ReserveResult(
            ok=False, turn_key=turn_key, reserve_cents=estimate, available_cents=available
        )

    account.balance_cents -= estimate
    db.add(
        CreditLedgerEntry(
            account_id=str(account.id),
            user_id=user_id,
            conversation_id=conversation_id,
            amount_cents=-estimate,
            balance_after_cents=account.balance_cents,
            idempotency_key=reserve_key,
            description="chat turn reserve",
            entry_metadata={"task": "chat_turn", "phase": "reserve"},
        )
    )
    db.add(
        AuditEvent(
            event_name="credit_reserved",
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id,
            status="succeeded",
            cost_cents=estimate,
            latency_ms=int((time.perf_counter() - started) * 1000),
            event_metadata={
                "task": "chat_turn",
                "reserve_cents": estimate,
                "available_after_cents": available - estimate,
            },
        )
    )
    await db.commit()
    return ReserveResult(
        ok=True, turn_key=turn_key, reserve_cents=estimate, available_cents=available
    )


async def settle_turn(
    db: AsyncSession,
    *,
    user_id: str,
    conversation_id: str,
    correlation_id: str,
    turn_key: str,
    tokens_used: int | None,
    model: str,
    tool_names: list[str] | None = None,
    stream_error: bool = False,
) -> int:
    """Settle a reserved turn against real usage; returns charged cents.

    Idempotent: a second settle for the same turn returns the recorded
    charge without touching the balance again. Unknown usage policy:
    release the reserve on stream error, charge the reserve amount on
    success (the provider did work; unmeasured is not free).
    """
    started = time.perf_counter()
    settle_key = f"chat:{turn_key}:settle"
    # Lock the account before the idempotency check so concurrent settles
    # for the same turn serialize and the second one observes the first
    # settlement instead of racing the unique key.
    account = await _get_account(db, user_id, for_update=True)
    existing = await _entry_by_key(db, settle_key)
    if existing is not None:
        meta = existing.entry_metadata or {}
        return int(meta.get("actual_cents", 0))

    reserve = settings.CREDIT_RESERVE_CENTS
    actual = actual_cost_cents(tokens_used)
    usage_unknown = actual is None
    if usage_unknown:
        actual = 0 if stream_error else reserve
    refund = reserve - actual
    account.balance_cents += refund
    db.add(
        CreditLedgerEntry(
            account_id=str(account.id),
            user_id=user_id,
            conversation_id=conversation_id,
            amount_cents=refund,
            balance_after_cents=account.balance_cents,
            idempotency_key=settle_key,
            description="chat turn settle",
            entry_metadata={
                "task": "chat_turn",
                "phase": "settle",
                "actual_cents": actual,
                "reserve_cents": reserve,
                "tokens_used": tokens_used,
                "usage_unknown": usage_unknown,
                "model": model,
                "tools": tool_names or [],
            },
        )
    )
    db.add(
        AuditEvent(
            event_name="credit_settled",
            user_id=user_id,
            conversation_id=conversation_id,
            correlation_id=correlation_id,
            status="succeeded",
            cost_cents=actual,
            tokens_used=tokens_used,
            model=model,
            latency_ms=int((time.perf_counter() - started) * 1000),
            event_metadata={
                "task": "chat_turn",
                "reserve_cents": reserve,
                "actual_cents": actual,
                "refunded_cents": refund,
                "usage_unknown": usage_unknown,
                "tools": tool_names or [],
            },
        )
    )
    await db.commit()
    return actual
