"""Seed rotation + demo cap (issue #102).

The seed script is not a package module, so it is loaded by path.
A fake session stands in for PostgreSQL, keyed by the entity each
select targets (same pattern as tests/unit/test_chat.py).
"""

import importlib.util
import pathlib
from unittest.mock import MagicMock

from app.core.security import hash_password, verify_password
from app.db.models import CreditAccount, User


def _load_seed_module():
    path = pathlib.Path(__file__).resolve().parents[2] / "scripts" / "seed_dev_user.py"
    spec = importlib.util.spec_from_file_location("seed_dev_user", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


seed_mod = _load_seed_module()


class _FakeSeedSession:
    def __init__(self, user=None, account=None):
        self.user = user
        self.account = account
        self.added = []
        self.committed = False

    async def execute(self, statement):
        entity = statement.column_descriptions[0].get("entity")
        result = MagicMock()
        if getattr(entity, "__name__", None) == "User":
            result.scalar_one_or_none.return_value = self.user
        else:
            result.scalar_one_or_none.return_value = self.account
        return result

    def add(self, obj):
        self.added.append(obj)
        if isinstance(obj, User):
            self.user = obj
        if isinstance(obj, CreditAccount):
            self.account = obj

    async def flush(self):
        if self.user is not None and self.user.id is None:
            self.user.id = "demo-1"

    async def commit(self):
        self.committed = True


async def test_seed_rotates_existing_password_and_applies_cap():
    user = User(
        id="demo-1", email="demo@example.com",
        password_hash=hash_password("old-password"), is_active=False,
    )
    account = CreditAccount(
        id="acct-1", user_id="demo-1", balance_cents=-120, cap_cents=10000
    )
    session = _FakeSeedSession(user=user, account=account)

    await seed_mod.apply_seed(
        session, email="demo@example.com",
        password="new-password", cap_cents=500,
    )

    # Rotation is real: new password works, the circulated old one does not.
    assert verify_password("new-password", user.password_hash)
    assert not verify_password("old-password", user.password_hash)
    assert user.is_active is True
    # Cap applied to the existing account; balance (spend) untouched.
    assert account.cap_cents == 500
    assert account.balance_cents == -120
    assert session.committed


async def test_seed_unchanged_password_keeps_hash_but_updates_cap():
    user = User(
        id="demo-1", email="demo@example.com",
        password_hash=hash_password("same-password"), is_active=True,
    )
    account = CreditAccount(
        id="acct-1", user_id="demo-1", balance_cents=0, cap_cents=500
    )
    session = _FakeSeedSession(user=user, account=account)
    original_hash = user.password_hash

    await seed_mod.apply_seed(
        session, email="demo@example.com",
        password="same-password", cap_cents=300,
    )

    assert user.password_hash == original_hash
    assert account.cap_cents == 300


async def test_seed_creates_user_and_account_with_demo_cap():
    session = _FakeSeedSession()

    user = await seed_mod.apply_seed(
        session, email="demo@example.com",
        password="demo-password", cap_cents=500,
    )

    assert verify_password("demo-password", user.password_hash)
    assert session.account is not None
    assert session.account.cap_cents == 500
    assert session.account.balance_cents == 0


def test_demo_cap_env_parsing(monkeypatch):
    monkeypatch.delenv("SEED_DEMO_CAP_CENTS", raising=False)
    assert seed_mod._demo_cap_cents() == 500
    monkeypatch.setenv("SEED_DEMO_CAP_CENTS", "750")
    assert seed_mod._demo_cap_cents() == 750
    monkeypatch.setenv("SEED_DEMO_CAP_CENTS", "not-a-number")
    assert seed_mod._demo_cap_cents() == 500
    monkeypatch.setenv("SEED_DEMO_CAP_CENTS", "0")
    assert seed_mod._demo_cap_cents() == 500
