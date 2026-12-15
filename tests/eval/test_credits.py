"""Eval test for credits/token cap (CLAUDE.md §7, ADR 008, ADR 024).

Proves: real usage measured; cap blocks/degrades + credit_cap_reached event.

SKIPPED: Credits not implemented yet (M4).
"""

import pytest

pytestmark = pytest.mark.skip(reason="Credits/token cap not implemented yet (M4)")


def test_credits_placeholder():
    """Placeholder for credits eval test."""
    pass
