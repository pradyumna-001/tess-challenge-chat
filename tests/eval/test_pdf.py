"""Eval test for PDF (CLAUDE.md §7, ADR 011, ADR 024).

Proves: response cites page/trecho; invalid PDF → legible error.

SKIPPED: PDF not implemented yet (M4).
"""

import pytest

pytestmark = pytest.mark.skip(reason="PDF not implemented yet (M4)")


def test_pdf_placeholder():
    """Placeholder for PDF eval test."""
    pass
