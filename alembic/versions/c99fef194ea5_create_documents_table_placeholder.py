"""create documents table (placeholder -- recovers missing migration history)

Revision ID: c99fef194ea5
Revises: 2b13c56d2387
Create Date: 2026-08-08

NOTE: this is a reconstructed placeholder. The original migration file that
generated revision c99fef194ea5 was lost locally (never committed / deleted)
after it had already been applied to the live database, which created the
`documents` table. This file is intentionally a no-op -- it exists only so
Alembic's local history is complete and a fresh environment can walk the
full chain without hitting a missing-revision error. The `documents` table
already exists on any database that reached this point; nothing further
needs to run here.
"""
from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision = "c99fef194ea5"
down_revision = "2b13c56d2387"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Intentional no-op -- see module docstring.
    pass


def downgrade() -> None:
    # Intentional no-op, mirrors upgrade().
    pass