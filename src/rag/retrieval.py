"""
Retrieval pipeline for the PDF RAG project.

Strategy: hybrid search (vector similarity + Postgres full-text search),
combined via Reciprocal Rank Fusion (RRF). See the accompanying explanation
for why RRF instead of raw score blending.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.rag.embeddings import embed_text
from src.rag.entities.model import DocumentChunk


@dataclass
class RetrievedChunk:
    chunk_id: int
    document_id: uuid.UUID
    page_number: int
    chunk_text: str
    score: float  # meaning differs per search type -- see each function
    chunk_type: str = "text"          # "text" | "image"
    image_url: str | None = None      # set only when chunk_type == "image"


def vector_search(
    db: Session,
    query: str,
    user_id: int,
    document_id: uuid.UUID | None = None,
    top_k: int = 10,
) -> list[RetrievedChunk]:
    """Pure semantic search using cosine distance over pgvector.

    score = 1 - cosine_distance, so 1.0 is a perfect match and it decreases
    from there (can go negative for very dissimilar vectors -- that's fine,
    it's only used for ranking/display, never compared across search types).
    """
    query_embedding = embed_text(query)
    distance = DocumentChunk.embedding.cosine_distance(query_embedding)

    stmt = select(DocumentChunk, distance.label("distance")).where(
        DocumentChunk.user_id == user_id
    )
    if document_id is not None:
        stmt = stmt.where(DocumentChunk.document_id == document_id)

    stmt = stmt.order_by(distance).limit(top_k)

    rows = db.execute(stmt).all()
    return [
        RetrievedChunk(
            chunk_id=row.DocumentChunk.id,
            document_id=row.DocumentChunk.document_id,
            page_number=row.DocumentChunk.page_number,
            chunk_text=row.DocumentChunk.chunk_text,
            score=1 - row.distance,
            chunk_type=row.DocumentChunk.chunk_type,
            image_url=row.DocumentChunk.image_url,
        )
        for row in rows
    ]


def keyword_search(
    db: Session,
    query: str,
    user_id: int,
    document_id: uuid.UUID | None = None,
    top_k: int = 10,
) -> list[RetrievedChunk]:
    """Keyword search using Postgres full-text search against the
    generated `chunk_text_tsv` column (see migrations/0001...).

    Catches exact terms (IDs, model numbers, names, acronyms) that semantic
    embeddings sometimes blur together.
    """
    ts_query = func.plainto_tsquery("english", query)
    rank = func.ts_rank(DocumentChunk.chunk_text_tsv, ts_query)

    stmt = (
        select(DocumentChunk, rank.label("rank"))
        .where(DocumentChunk.user_id == user_id)
        .where(DocumentChunk.chunk_text_tsv.op("@@")(ts_query))
    )
    if document_id is not None:
        stmt = stmt.where(DocumentChunk.document_id == document_id)

    stmt = stmt.order_by(rank.desc()).limit(top_k)

    rows = db.execute(stmt).all()
    return [
        RetrievedChunk(
            chunk_id=row.DocumentChunk.id,
            document_id=row.DocumentChunk.document_id,
            page_number=row.DocumentChunk.page_number,
            chunk_text=row.DocumentChunk.chunk_text,
            score=row.rank,
            chunk_type=row.DocumentChunk.chunk_type,
            image_url=row.DocumentChunk.image_url,
        )
        for row in rows
    ]


def hybrid_search(
    db: Session,
    query: str,
    user_id: int,
    document_id: uuid.UUID | None = None,
    top_k: int = 8,
    candidate_k: int = 20,
    rrf_k: int = 60,
) -> list[RetrievedChunk]:
    """Combine vector + keyword search using Reciprocal Rank Fusion.

    RRF only looks at each list's *rank position*, not its raw score, which
    is why it's used here instead of averaging cosine similarity and
    ts_rank directly -- those two numbers live on unrelated scales, so any
    blend of them would be arbitrary. rrf_k=60 is the standard default from
    the original RRF paper; it just controls how quickly rank position
    stops mattering (higher = flatter, top ranks matter relatively less).
    """
    vector_results = vector_search(db, query, user_id, document_id, top_k=candidate_k)
    keyword_results = keyword_search(db, query, user_id, document_id, top_k=candidate_k)

    fused_scores: dict[int, float] = {}
    chunk_lookup: dict[int, RetrievedChunk] = {}

    for rank, chunk in enumerate(vector_results):
        fused_scores[chunk.chunk_id] = fused_scores.get(chunk.chunk_id, 0.0) + 1 / (rrf_k + rank + 1)
        chunk_lookup[chunk.chunk_id] = chunk

    for rank, chunk in enumerate(keyword_results):
        fused_scores[chunk.chunk_id] = fused_scores.get(chunk.chunk_id, 0.0) + 1 / (rrf_k + rank + 1)
        chunk_lookup.setdefault(chunk.chunk_id, chunk)

    ranked_ids = sorted(fused_scores, key=lambda cid: fused_scores[cid], reverse=True)

    results = []
    for cid in ranked_ids[:top_k]:
        chunk = chunk_lookup[cid]
        chunk.score = fused_scores[cid]  # now an RRF score, comparable across the fused list
        results.append(chunk)
    return results


def format_context(chunks: list[RetrievedChunk]) -> str:
    """Turn retrieved chunks into a single context string for an LLM prompt,
    tagged with document/page/type so the model can cite sources and knows
    when a piece of context came from an image (logo/chart/photo) rather
    than body text.
    """
    parts = []
    for c in chunks:
        tag = f"[document_id={c.document_id} page={c.page_number} type={c.chunk_type}]"
        parts.append(f"{tag}\n{c.chunk_text}")
    return "\n\n---\n\n".join(parts)