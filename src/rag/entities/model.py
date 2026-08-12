from datetime import UTC, datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import Column, Computed, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import TSVECTOR, UUID
from sqlalchemy.orm import deferred

from core.database import Base


class DocumentChunk(Base):
    __tablename__ = "document_chunks"

    id = Column(Integer, primary_key=True, index=True, nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    document_id = Column(
        UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False, index=True
    )
    chunk_type = Column(String, nullable=False, server_default="text")  # "text" | "image"
    image_url = Column(String, nullable=True)
    source_ref = Column(String, nullable=True)     # picture.self_ref, for tracing an image chunk back to its source
    picture_class = Column(String, nullable=True)  # "logo" | "chart" | "photo" | None
    page_number = Column(Integer, nullable=False)
    chunk_text = Column(Text, nullable=False)
    embedding = Column(Vector(384), nullable=False)  # BAAI/bge-small-en-v1.5 (sentence-transformers)
    # Postgres GENERATED ALWAYS column (added by the search-indexes migration).
    # It's computed by the database itself from chunk_text -- never set this
    # from Python code. It's mapped here (deferred=True keeps it out of
    # normal SELECT * loads, since it's only needed for full-text search
    # queries in retrieval.py, not everyday chunk access) purely so
    # SQLAlchemy/retrieval.py can reference DocumentChunk.chunk_text_tsv.
    chunk_text_tsv = deferred(
        Column(
            TSVECTOR,
            Computed("to_tsvector('english', chunk_text)", persisted=True),
        )
    )
    created_at = Column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        server_default="now()",
        nullable=False,
    )