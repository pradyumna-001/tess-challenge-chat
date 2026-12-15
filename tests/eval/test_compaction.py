"""Eval test for compaction (CLAUDE.md §7, ADR 005, ADR 024).

Proves: long conversation compacts without interruption; answers probe questions about early facts.

SKIPPED: Compaction not implemented yet (M4).
"""

import pytest

pytestmark = pytest.mark.skip(reason="Compaction not implemented yet (M4)")


def test_compaction_placeholder():
    """Placeholder for compaction eval test."""
    pass
