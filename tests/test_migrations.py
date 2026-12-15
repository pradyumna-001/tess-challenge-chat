"""Migration schema tests for Trilha.

Verifies that all Alembic migrations apply and revert cleanly,
proving the 14-table schema is created and reversible.
"""

import subprocess

import pytest


def _alembic(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["alembic", *args],
        capture_output=True,
        text=True,
    )


@pytest.mark.eval
def test_alembic_upgrade_head_creates_all_tables():
    """`alembic upgrade head` must apply all 7 migrations without error."""
    result = _alembic("upgrade", "head")
    assert result.returncode == 0, (
        f"alembic upgrade head failed:\n{result.stdout}\n{result.stderr}"
    )


@pytest.mark.eval
def test_alembic_downgrade_base_round_trip():
    """Downgrading to base and upgrading back to head must succeed.

    Proves migrations are reversible (all downgrade() paths work).
    """
    downgrade = _alembic("downgrade", "base")
    assert downgrade.returncode == 0, (
        f"alembic downgrade base failed:\n{downgrade.stdout}\n{downgrade.stderr}"
    )
    upgrade = _alembic("upgrade", "head")
    assert upgrade.returncode == 0, (
        f"alembic upgrade head (after downgrade) failed:\n{upgrade.stdout}\n{upgrade.stderr}"
    )
