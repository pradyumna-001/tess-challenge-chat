"""Eval test for tool sad path (CLAUDE.md §7, ADR 006, ADR 024).

Proves: dead URL / timeout / huge page → clear fallback + tool_call_failed event.

SKIPPED: Tools not implemented yet (M3).
"""

import pytest

pytestmark = pytest.mark.skip(reason="Tools not implemented yet (M3)")


def test_tool_sad_path_placeholder():
    """Placeholder for tool sad path eval test."""
    pass
