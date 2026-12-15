"""Eval test for sharing (CLAUDE.md §7, ADR 015, ADR 024).

Proves: link opens read-only; revocation denies access; events registered.

SKIPPED: Sharing not implemented yet (M4).
"""

import pytest

pytestmark = pytest.mark.skip(reason="Sharing not implemented yet (M4)")


def test_sharing_placeholder():
    """Placeholder for sharing eval test."""
    pass
