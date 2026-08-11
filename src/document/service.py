import os

os.environ.setdefault("TORCHDYNAMO_DISABLE", "1")

import io
import logging
import uuid

from fastapi import BackgroundTasks, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from core.database import Session as DBSessionFactory
from core.supabase_client import supabase
from src.document.entities.model import Document
from src.rag.chunking import chunk_page_text
from src.rag.embeddings import embed_texts
from src.rag.entities.model import DocumentChunk

from docling.datamodel.base_models import DocumentStream
from docling.document_converter import DocumentConverter


logger = logging.getLogger(__name__)


BUCKET_NAME = "documents"

# Reuse a single converter across requests: it lazily loads layout/OCR/table
# models on first use, so constructing it per-call would be wasteful.
_docling_converter = DocumentConverter()


def _extract_pages(pdf_bytes: bytes) -> list[tuple[int, str]]:
    """Extract text (paragraphs + tables as markdown) from each page of the PDF.

    Uses Docling for layout-aware parsing, which also OCRs scanned/image-only
    pages automatically (pdfplumber could not).

    Returns a list of (page_number, page_text) tuples, 1-indexed by page number.
    """
    source = DocumentStream(name="document.pdf", stream=io.BytesIO(pdf_bytes))
    result = _docling_converter.convert(source)
    doc = result.document

    num_pages = len(doc.pages)  # doc.pages is keyed by 1-indexed page number

    pages: list[tuple[int, str]] = []
    for page_number in range(1, num_pages + 1):
        # export_to_markdown(page_no=...) restricts the export to that page,
        # already rendering any tables on it as markdown.
        page_text = doc.export_to_markdown(page_no=page_number).strip()
        pages.append((page_number, page_text))

    return pages


def create_chunks_for_document(
    db: Session,
    document_id: uuid.UUID,
    user_id: int,
    pages: list[tuple[int, str]],  # (page_number, page_text)
) -> None:
    """
    For each page's extracted text: split into chunks, embed them in a batch,
    and insert DocumentChunk rows.
    """
    # Step 1: build a flat list of (page_number, chunk_text) across all pages
    page_chunk_pairs: list[tuple[int, str]] = []
    for page_number, text in pages:
        for chunk_text in chunk_page_text(text):
            page_chunk_pairs.append((page_number, chunk_text))

    if not page_chunk_pairs:
        return  # nothing to embed (e.g. all pages were empty)

    # Step 2: embed all chunks in one batch call (much faster than one-by-one)
    texts = [chunk_text for _, chunk_text in page_chunk_pairs]
    embeddings = embed_texts(texts)

    # Step 3: insert DocumentChunk rows
    chunk_rows = [
        DocumentChunk(
            user_id=user_id,
            document_id=document_id,
            page_number=page_number,
            chunk_text=chunk_text,
            embedding=embedding,
        )
        for (page_number, chunk_text), embedding in zip(page_chunk_pairs, embeddings)
    ]
    db.add_all(chunk_rows)
    db.commit()


def _process_document(document_id: uuid.UUID, user_id: int, filename: str, file_bytes: bytes) -> None:
    """Runs in the background, after the HTTP response has already been sent.

    Opens its own DB session rather than reusing the request's session, since
    the request-scoped session (from the `Depends(get_db)` pattern) is closed
    as soon as the response finishes -- using it here would raise
    'session is closed' errors intermittently, depending on timing.
    """
    db = DBSessionFactory()
    try:
        document = db.get(Document, document_id)
        if document is None:
            # Extremely unlikely (row was created moments ago), but guards
            # against a race/deletion between request and background run.
            logger.error("Document %s vanished before background processing", document_id)
            return

        try:
            pages = _extract_pages(file_bytes)
        except Exception:
            logger.exception(
                "PDF extraction failed for document_id=%s filename=%s",
                document_id,
                filename,
            )
            pages = []

        has_text = any(text for _, text in pages)

        if not has_text:
            document.status = "failed"
            db.commit()
            return

        document.page_count = len(pages)
        document.status = "ready"
        db.commit()

        create_chunks_for_document(db, document_id=document_id, user_id=user_id, pages=pages)
    finally:
        db.close()


def _delete_document_rows_and_file(document: Document, user_id: int, db: Session) -> None:
    """Shared cleanup logic: remove a document's chunks, its own row, and its
    storage file. Used by both delete_document() (explicit user request) and
    upload_document() (automatic replace-on-upload).
    """
    db.query(DocumentChunk).filter(
        DocumentChunk.document_id == document.id,
        DocumentChunk.user_id == user_id,
    ).delete(synchronize_session=False)

    db.delete(document)
    db.commit()

    try:
        supabase.storage.from_(BUCKET_NAME).remove([document.storage_path])
    except Exception:
        logger.warning(
            "Failed to delete storage file for document_id=%s (path=%s) -- "
            "DB rows were already removed successfully.",
            document.id,
            document.storage_path,
        )


def upload_document(
    file: UploadFile,
    user_id: int,
    db: Session,
    background_tasks: BackgroundTasks,
) -> Document:
    # 0. One document per user: if they already have one, replace it --
    #    delete the old document's chunks/row/storage file automatically
    #    before proceeding with the new upload, rather than rejecting the
    #    request.
    existing = db.query(Document).filter(Document.user_id == user_id).first()
    if existing is not None:
        _delete_document_rows_and_file(existing, user_id, db)

    # 1. Validate the file is a PDF
    if file.content_type != "application/pdf":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Only PDF files are supported",
        )

    # 2. Read the uploaded file into memory once (reused for storage + extraction)
    file_bytes = file.file.read()
    if not file_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Uploaded file is empty")

    # 3. Generate the document's id up front so it can be reused as the
    #    storage key -- avoids a second DB round trip just to learn the id.
    document_id = uuid.uuid4()
    storage_path = f"{user_id}/{document_id}.pdf"

    try:
        supabase.storage.from_(BUCKET_NAME).upload(
            path=storage_path,
            file=file_bytes,
            file_options={"content-type": "application/pdf"},
        )
    except Exception as exc:  # storage upload failure is a genuine request error
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Failed to upload file to storage",
        ) from exc

    # 4. Create the Document row (status: processing), reusing the same id
    document = Document(
        id=document_id,
        user_id=user_id,
        filename=file.filename,
        storage_path=storage_path,
        status="processing",
    )
    db.add(document)
    db.commit()
    # no db.refresh() needed here -- we already know document.id, and
    # created_at/status were set client-side above, not server-side

    # 5. Schedule extraction + chunking + embedding to run AFTER this
    #    response is sent, instead of blocking the request on it.
    background_tasks.add_task(
        _process_document,
        document_id=document_id,
        user_id=user_id,
        filename=file.filename,
        file_bytes=file_bytes,
    )

    return document


def delete_document(document_id: uuid.UUID, user_id: int, db: Session) -> None:
    """Fully delete a document: its chunks, its DB row, and its storage file.

    Scoped by user_id (same pattern as get_document) so a user can't delete
    someone else's document by guessing/enumerating a UUID.
    """
    document = (
        db.query(Document)
        .filter(Document.id == document_id, Document.user_id == user_id)
        .first()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")

    _delete_document_rows_and_file(document, user_id, db)


def get_document(document_id: uuid.UUID, user_id: int, db: Session) -> Document:
    """Fetch a single document, scoped to the requesting user.

    Scoping by user_id (not just document_id) means someone can't view
    another user's document just by guessing/enumerating a UUID.
    """
    document = (
        db.query(Document)
        .filter(Document.id == document_id, Document.user_id == user_id)
        .first()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return document