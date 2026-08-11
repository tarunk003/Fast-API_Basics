"""
Embedding generation for ingestion (embed_texts) and retrieval (embed_text).

Uses a local sentence-transformers model instead of a paid API:
  - free forever, no API key, no rate limits, no billing setup
  - runs on CPU fine at this model size (~130MB, fast for short chunks)

Install:
    uv add sentence-transformers

First run will download the model (~130MB) and cache it locally.
"""

from sentence_transformers import SentenceTransformer

EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIM = 384

_model = SentenceTransformer(EMBEDDING_MODEL_NAME)

# BGE models are trained with an asymmetric convention: queries get a fixed
# instruction prefix that tells the model "this text is a search query, find
# passages relevant to it"; the passages/chunks being searched do NOT get
# this prefix. Skipping it (or adding it to both sides) measurably hurts
# retrieval quality with these models, per the model authors' own docs.
_QUERY_PREFIX = "Represent this sentence for searching relevant passages: "


def embed_texts(texts: list[str]) -> list[list[float]]:
    """
    Generate embeddings for multiple document chunks (ingestion side).

    Uses BAAI/bge-small-en-v1.5. Each embedding has 384 dimensions.
    """
    if not texts:
        return []

    embeddings = _model.encode(texts, normalize_embeddings=True)
    return embeddings.tolist()


def embed_text(text: str) -> list[float]:
    """
    Generate an embedding for a single query (retrieval side).

    Applies the BGE query instruction prefix -- see _QUERY_PREFIX above.
    """
    embedding = _model.encode(_QUERY_PREFIX + text, normalize_embeddings=True)
    return embedding.tolist()
