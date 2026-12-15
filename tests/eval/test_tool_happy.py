"""Eval test for tool happy path (CLAUDE.md §7, ADR 006, ADR 024).

Proves: internet question → response with cited source + audit.

SKIPPED: Tools not implemented yet (M3).
"""

import pytest

pytestmark = pytest.mark.skip(reason="Tools not implemented yet (M3)")


def test_tool_happy_path_placeholder():
    """Placeholder for tool happy path eval test."""
    pass
