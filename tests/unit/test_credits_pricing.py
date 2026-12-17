"""Unit tests for credit pricing/availability math (issue #13)."""

from app.db.models import CreditAccount
from app.services.credits import actual_cost_cents, available_cents


def test_available_cents_is_cap_plus_balance():
    account = CreditAccount(user_id="u1", balance_cents=-250, cap_cents=10000)
    assert available_cents(account) == 9750


def test_actual_cost_unknown_usage_is_none():
    assert actual_cost_cents(None) is None


def test_actual_cost_zero_tokens_is_zero():
    assert actual_cost_cents(0) == 0


def test_actual_cost_prices_real_usage_with_one_cent_floor():
    # 2000 tokens at 0.05 cents/1k = 0.1 → floor of 1 cent.
    assert actual_cost_cents(2000) == 1
    # 100k tokens at 0.05 cents/1k = 5 cents.
    assert actual_cost_cents(100_000) == 5
