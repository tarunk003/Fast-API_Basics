"""
API route to test the retrieval + generation pipeline via Postman.

Mount this router in your main FastAPI app, e.g. in main.py:

    from src.rag.router import router as rag_router
    app.include_router(rag_router)
"""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from core.database import get_db
from src.rag.generation import GeneratedAnswer, answer_question
from src.users.service import get_current_user

router = APIRouter(prefix="/rag", tags=["rag"])


class AskRequest(BaseModel):
    query: str
    document_id: uuid.UUID | None = None  # optional: restrict search to one document
    top_k: int = 8


class SourceOut(BaseModel):
    chunk_id: int
    document_id: uuid.UUID
    page_number: int
    chunk_text: str
    score: float
    chunk_type: str
    image_url: str | None = None


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceOut]


@router.post("/ask", response_model=AskResponse)
def ask(
    payload: AskRequest,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
) -> AskResponse:
    if not payload.query.strip():
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "query cannot be empty")

    result: GeneratedAnswer = answer_question(
        db,
        query=payload.query,
        user_id=current_user.id,
        document_id=payload.document_id,
        top_k=payload.top_k,
    )

    return AskResponse(
        answer=result.answer,
        sources=[
            SourceOut(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                page_number=c.page_number,
                chunk_text=c.chunk_text,
                score=c.score,
                chunk_type=c.chunk_type,
                image_url=c.image_url,
            )
            for c in result.sources
        ],
    )