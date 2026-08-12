"""add image chunk columns to document_chunks

Revision ID: 3f7fd5ff7ff3
Revises: 4677088428d3
Create Date: 2026-08-11 15:42:35.070526

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '3f7fd5ff7ff3'
down_revision: Union[str, Sequence[str], None] = '4677088428d3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column('document_chunks', sa.Column('chunk_type', sa.String(), server_default='text', nullable=False))
    op.add_column('document_chunks', sa.Column('image_url', sa.String(), nullable=True))
    op.add_column('document_chunks', sa.Column('source_ref', sa.String(), nullable=True))
    op.add_column('document_chunks', sa.Column('picture_class', sa.String(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('document_chunks', 'picture_class')
    op.drop_column('document_chunks', 'source_ref')
    op.drop_column('document_chunks', 'image_url')
    op.drop_column('document_chunks', 'chunk_type')