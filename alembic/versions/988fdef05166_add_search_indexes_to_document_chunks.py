"""add search indexes to document_chunks

Revision ID: 988fdef05166
Revises: 8a77f925b730
Create Date: 2026-08-10 15:16:39.199629

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '988fdef05166'
down_revision: Union[str, Sequence[str], None] = '8a77f925b730'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1. pgvector extension (no-op if Supabase already has it enabled)
    op.execute("create extension if not exists vector")
 
    # 2. HNSW ANN index on the embedding column.
    #    Raw SQL (op.execute) is used instead of op.create_index because
    #    Alembic/SQLAlchemy's create_index doesn't know about pgvector's
    #    "using hnsw (... vector_cosine_ops)" index method syntax.
    op.execute(
        """
        create index if not exists document_chunks_embedding_hnsw_idx
            on document_chunks
            using hnsw (embedding vector_cosine_ops)
        """
    )
    op.execute(
        """
        alter table document_chunks
            add column if not exists chunk_text_tsv tsvector
            generated always as (to_tsvector('english', chunk_text)) stored
        """
    )
 
    # 4. Composite index for the common (user_id, document_id) filter.
    #    This one IS expressible with the normal Alembic API.
    op.create_index(
        "document_chunks_user_document_idx",
        "document_chunks",
        ["user_id", "document_id"],
    )
 
 
def downgrade() -> None:
    op.drop_index("document_chunks_user_document_idx", table_name="document_chunks")
    op.execute("drop index if exists document_chunks_text_tsv_idx")
    op.execute("alter table document_chunks drop column if exists chunk_text_tsv")
    op.execute("drop index if exists document_chunks_embedding_hnsw_idx")
    # Not dropping the `vector` extension on downgrade -- other tables/migrations
    # may depend on it, and dropping it is a destructive, project-wide decision
    # that shouldn't happen implicitly as a side effect of this migration.