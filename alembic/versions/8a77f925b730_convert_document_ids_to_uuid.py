"""convert document id and document_chunks.document_id to UUID

Revision ID: 8a77f925b730
Revises: c99fef194ea5
Create Date: 2026-08-08

NOTE: this migration is destructive -- it truncates both `documents` and
`document_chunks` before changing column types. Only run this if those
tables have no data you need to keep (confirmed pre-launch / no real rows).
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision = "8a77f925b730"
down_revision = "c99fef194ea5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("TRUNCATE TABLE document_chunks, documents RESTART IDENTITY CASCADE")

    op.drop_constraint(
        "document_chunks_document_id_fkey",
        "document_chunks",
        type_="foreignkey",
    )

    op.drop_column("documents", "id")
    op.add_column(
        "documents",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
    )
    op.create_primary_key("documents_pkey", "documents", ["id"])

    op.drop_column("document_chunks", "document_id")
    op.add_column(
        "document_chunks",
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            nullable=False,
        ),
    )
    op.create_index(
        op.f("ix_document_chunks_document_id"),
        "document_chunks",
        ["document_id"],
    )

    op.create_foreign_key(
        "document_chunks_document_id_fkey",
        "document_chunks",
        "documents",
        ["document_id"],
        ["id"],
    )


def downgrade() -> None:
    op.execute("TRUNCATE TABLE document_chunks, documents RESTART IDENTITY CASCADE")

    op.drop_constraint(
        "document_chunks_document_id_fkey",
        "document_chunks",
        type_="foreignkey",
    )
    op.drop_index(op.f("ix_document_chunks_document_id"), table_name="document_chunks")

    op.drop_column("document_chunks", "document_id")
    op.add_column(
        "document_chunks",
        sa.Column("document_id", sa.Integer(), nullable=False),
    )

    op.drop_column("documents", "id")
    op.add_column(
        "documents",
        sa.Column("id", sa.Integer(), nullable=False),
    )
    op.create_primary_key("documents_pkey", "documents", ["id"])

    op.create_index(
        op.f("ix_document_chunks_document_id"),
        "document_chunks",
        ["document_id"],
    )
    op.create_foreign_key(
        "document_chunks_document_id_fkey",
        "document_chunks",
        "documents",
        ["document_id"],
        ["id"],
    )