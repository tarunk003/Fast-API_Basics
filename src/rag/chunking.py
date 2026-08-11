def chunk_page_text(
    text: str,
    chunk_size: int = 300,
    overlap: int = 50,
) -> list[str]:
    """
    Splits a single page's text into overlapping chunks.

    chunk_size: target number of words per chunk (~300 words is a reasonable
                default for RAG — enough context, not too large for retrieval).
    overlap: number of words repeated between consecutive chunks, so a sentence
             split across a chunk boundary still has context on both sides.
    """
    words = text.split()
    if not words:
        return []

    if len(words) <= chunk_size:
        return [text.strip()]

    chunks = []
    start = 0
    while start < len(words):
        end = start + chunk_size
        chunk_words = words[start:end]
        chunks.append(" ".join(chunk_words).strip())
        if end >= len(words):
            break
        start = end - overlap  # step forward, but re-include the overlap window

    return chunks