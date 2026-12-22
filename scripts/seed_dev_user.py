"""Seed the demo/admin user + credit account from environment variables.

Only runs when both SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD are set.
Runs on every deploy (Dockerfile CMD), so it doubles as the rotation
path for the public demo account (issue #102):

- If the user exists and the stored hash does not match
  SEED_ADMIN_PASSWORD, the hash is updated — changing the env var and
  redeploying really rotates the password (the old one stops working).
- The demo credit cap comes from SEED_DEMO_CAP_CENTS (default 500 =
  US$ 5.00) and is applied to the existing account too, not only at
  creation. Note the balance is untouched: spendable remainder stays
  ``cap_cents + balance_cents``, so an account that already spent
  more than the new cap stays blocked until the owner decides
  otherwise.
- The seeded user is (re)activated so the demo login works after a
  rotation deploy.

Never commits credentials; the password only ever lives in the
deployment environment.
"""

import asyncio
import os
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.security import hash_password, verify_password  # noqa: E402
from app.db.models import Base, CreditAccount, User  # noqa: E402
from app.db.session import AsyncSessionLocal, engine  # noqa: E402

DEFAULT_DEMO_CAP_CENTS = 500


def _demo_cap_cents() -> int:
    """Demo cap from SEED_DEMO_CAP_CENTS, defaulting to US$ 5.00.

    Invalid or non-positive values fall back to the default instead of
    failing the deploy or silently granting an unbounded demo.
    """
    raw = os.getenv("SEED_DEMO_CAP_CENTS", "").strip()
    if not raw:
        return DEFAULT_DEMO_CAP_CENTS
    try:
        value = int(raw)
    except ValueError:
        print("seed: SEED_DEMO_CAP_CENTS is not an integer — using default 500")
        return DEFAULT_DEMO_CAP_CENTS
    if value <= 0:
        print("seed: SEED_DEMO_CAP_CENTS must be positive — using default 500")
        return DEFAULT_DEMO_CAP_CENTS
    return value


def _password_matches(password: str, password_hash: str) -> bool:
    """True when the stored hash already matches ``password``.

    A malformed stored hash counts as a mismatch so the seed repairs
    it by rotating instead of crashing the deploy.
    """
    try:
        return verify_password(password, password_hash)
    except Exception:  # noqa: BLE001 — malformed hash: rotate to repair
        return False


async def apply_seed(
    session: AsyncSession, *, email: str, password: str, cap_cents: int
) -> User:
    """Create or rotate the seeded user and apply the demo cap."""
    result = await session.execute(select(User).where(User.email == email))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(
            email=email, password_hash=hash_password(password), is_active=True
        )
        session.add(user)
        await session.flush()
        print("seed: created user")
    else:
        if _password_matches(password, user.password_hash):
            print("seed: user exists, password unchanged")
        else:
            user.password_hash = hash_password(password)
            print("seed: rotated user password")
        user.is_active = True

    result = await session.execute(
        select(CreditAccount).where(CreditAccount.user_id == user.id)
    )
    account = result.scalar_one_or_none()
    if account is None:
        session.add(
            CreditAccount(user_id=user.id, balance_cents=0, cap_cents=cap_cents)
        )
        print(f"seed: created credit account (cap {cap_cents} cents)")
    elif account.cap_cents != cap_cents:
        account.cap_cents = cap_cents
        print(f"seed: applied demo cap {cap_cents} cents to existing account")
    await session.commit()
    return user


async def seed() -> None:
    email = os.getenv("SEED_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("SEED_ADMIN_PASSWORD", "")
    if not email or not password:
        print("seed: SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD not set — skipping")
        return

    async with AsyncSessionLocal() as session:
        await apply_seed(
            session,
            email=email,
            password=password,
            cap_cents=_demo_cap_cents(),
        )


async def main() -> None:
    # Ensure tables exist (dev convenience; Alembic is authoritative in prod).
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await seed()


if __name__ == "__main__":
    asyncio.run(main())
