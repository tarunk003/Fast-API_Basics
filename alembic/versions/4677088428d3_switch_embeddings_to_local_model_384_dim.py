"""switch embeddings to local model 384 dim

Revision ID: 4677088428d3
Revises: 988fdef05166
Create Date: 2026-08-10 16:27:35.178692

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '4677088428d3'
down_revision: Union[str, Sequence[str], None] = '988fdef05166'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None



def upgrade() -> None:
    # Wipe existing rows -- their embeddings are the wrong dimension/model
    # and can't be reused.
    op.execute("truncate table document_chunks")

    # Drop the old HNSW index before changing the column type -- Postgres
    # won't let you alter a column's vector dimension while an index built
    # against the old dimension still references it.
    op.execute("drop index if exists document_chunks_embedding_hnsw_idx")

    # Change the column from vector(1536) to vector(384).
    op.execute("alter table document_chunks alter column embedding type vector(384)")

    # Recreate the HNSW index against the new (empty) column.
    op.execute(
        """
        create index document_chunks_embedding_hnsw_idx
            on document_chunks
            using hnsw (embedding vector_cosine_ops)
        """
    )


def downgrade() -> None:
    op.execute("truncate table document_chunks")
    op.execute("drop index if exists document_chunks_embedding_hnsw_idx")
    op.execute("alter table document_chunks alter column embedding type vector(1536)")
    op.execute(
        """
        create index document_chunks_embedding_hnsw_idx
            on document_chunks
            using hnsw (embedding vector_cosine_ops)
        """
    )
