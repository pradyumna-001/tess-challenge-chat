"""Credit balance route (issue #23).

``GET /credits`` returns the current user's credit balance snapshot:
spendable remainder, spent amount, cap, and whether the cap is
reached (the remainder cannot cover the next turn's reserve).
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_manager
from app.db.session import get_db
from app.services import credits

router = APIRouter(tags=["credits"])


class CreditBalanceOut(BaseModel):
    available_cents: int
    spent_cents: int
    cap_cents: int
    currency: str
    cap_reached: bool


@router.get("/credits", response_model=CreditBalanceOut)
async def get_credit_balance(
    current_user=Depends(get_current_manager),
    db: AsyncSession = Depends(get_db),
) -> CreditBalanceOut:
    snapshot = await credits.get_balance(db, str(current_user.id))
    return CreditBalanceOut(
        available_cents=snapshot.available_cents,
        spent_cents=snapshot.spent_cents,
        cap_cents=snapshot.cap_cents,
        currency=snapshot.currency,
        cap_reached=snapshot.cap_reached,
    )
