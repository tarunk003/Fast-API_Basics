"""
Answer generation for the PDF RAG pipeline, using Groq's hosted OpenAI OSS
models (fast, cheap inference of the open-weight gpt-oss models).

Takes the chunks returned by src.rag.retrieval.hybrid_search() and produces
a final answer, grounded in that context and citing sources back to the
document/page they came from.

Requires:
    uv add groq

And a GROQ_API_KEY environment variable (get one at https://console.groq.com).
"""

from __future__ import annotations

from dataclasses import dataclass

from groq import Groq
from sqlalchemy.orm import Session

from src.rag.retrieval import RetrievedChunk, format_context, hybrid_search

# "openai/gpt-oss-120b" is the larger/more capable OSS model Groq hosts;
# "openai/gpt-oss-20b" is smaller/cheaper/faster. Swap if you want to trade
# quality for latency/cost.
CHAT_MODEL_NAME = "openai/gpt-oss-120b"

_client = Groq()  # reads GROQ_API_KEY from the environment

SYSTEM_PROMPT = """\
You are a document Q&A assistant. Answer the user's question using ONLY the
provided context below. Each context block is tagged with its source, like
[document_id=... page=...].

Rules:
- If the answer isn't in the context, say you don't have enough information
  to answer -- do not guess or use outside knowledge.
- After every claim, cite the source it came from in the format
  (document_id, page N), using the values from the context tags.
- Be concise. Don't repeat the context verbatim; synthesize it.
"""


@dataclass
class GeneratedAnswer:
    answer: str
    sources: list[RetrievedChunk]  # the chunks actually passed as context


def generate_answer(query: str, chunks: list[RetrievedChunk]) -> GeneratedAnswer:
    """Call the LLM with retrieved chunks as grounding context."""
    if not chunks:
        return GeneratedAnswer(
            answer="I don't have enough information in your documents to answer that.",
            sources=[],
        )

    context = format_context(chunks)
    user_message = f"Context:\n{context}\n\nQuestion: {query}"

    response = _client.chat.completions.create(
        model=CHAT_MODEL_NAME,
        temperature=0.2,  # low temperature: factual QA-over-context, not creative writing
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_message},
        ],
    )

    return GeneratedAnswer(answer=response.choices[0].message.content, sources=chunks)


def answer_question(
    db: Session,
    query: str,
    user_id: int,
    document_id=None,
    top_k: int = 8,
) -> GeneratedAnswer:
    """End-to-end: retrieve relevant chunks, then generate a cited answer.

    This is the function you'll actually call from an API endpoint.
    """
    chunks = hybrid_search(db, query=query, user_id=user_id, document_id=document_id, top_k=top_k)
    return generate_answer(query, chunks)