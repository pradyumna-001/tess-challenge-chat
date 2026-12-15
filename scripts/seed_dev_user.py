"""Seed a dev user + credit account from environment variables.

Only runs when both SEED_ADMIN_EMAIL and SEED_ADMIN_PASSWORD are set.
Intended for local dev / first Railway deploy; never commits credentials.
"""

import asyncio
import os
import sys

from sqlalchemy import select

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.security import hash_password  # noqa: E402
from app.db.models import Base, CreditAccount, User  # noqa: E402
from app.db.session import AsyncSessionLocal, engine  # noqa: E402


async def seed() -> None:
    email = os.getenv("SEED_ADMIN_EMAIL", "").strip().lower()
    password = os.getenv("SEED_ADMIN_PASSWORD", "")
    if not email or not password:
        print("seed: SEED_ADMIN_EMAIL / SEED_ADMIN_PASSWORD not set — skipping")
        return

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.email == email))
        user = result.scalar_one_or_none()
        if user is None:
            user = User(email=email, password_hash=hash_password(password))
            session.add(user)
            await session.flush()
            print(f"seed: created user {email}")
        else:
            print(f"seed: user {email} already exists")

        result = await session.execute(
            select(CreditAccount).where(CreditAccount.user_id == user.id)
        )
        account = result.scalar_one_or_none()
        if account is None:
            session.add(CreditAccount(user_id=user.id, balance_cents=0, cap_cents=10000))
            print("seed: created credit account (cap 100.00 USD)")
        await session.commit()


async def main() -> None:
    # Ensure tables exist (dev convenience; Alembic is authoritative in prod).
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await seed()


if __name__ == "__main__":
    asyncio.run(main())
