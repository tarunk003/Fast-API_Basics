import os

os.environ.setdefault("TORCHDYNAMO_DISABLE", "1")

import logging
import uuid

from fastapi import BackgroundTasks, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from core.database import Session as DBSessionFactory
from core.supabase_client import supabase
from src.document.entities.model import Document
from src.rag.chunking import chunk_page_text
from src.rag.docling_pipeline import convert_pdf, extract_page_images
from src.rag.embeddings import embed_texts
from src.rag.entities.model import DocumentChunk


logger = logging.getLogger(__name__)

BUCKET_NAME = "documents"


def create_chunks_for_document(
    db: Session,
    document_id: uuid.UUID,
    user_id: int,
    pages: list[tuple[int, str]],
    image_records: list[dict] | None = None,
) -> None:
    """
    For each page's extracted text AND each extracted image: split/collect
    into chunks, embed them all in one batch, and insert DocumentChunk rows.
    """
    image_records = image_records or []

    # entries: (page_number, text, chunk_type, image_url, source_ref, picture_class)
    entries: list[tuple] = []

    for page_number, text in pages:
        for chunk_text in chunk_page_text(text):
            entries.append((page_number, chunk_text, "text", None, None, None))

    for rec in image_records:
        entries.append((
            rec["page_number"],
            rec["text"],
            "image",
            rec.get("image_url"),
            rec["source_ref"],
            rec.get("picture_class"),
        ))

    if not entries:
        return  # nothing to embed (e.g. all pages were empty and no images extracted)

    texts = [e[1] for e in entries]
    embeddings = embed_texts(texts)

    chunk_rows = [
        DocumentChunk(
            user_id=user_id,
            document_id=document_id,
            page_number=page_number,
            chunk_text=chunk_text,
            embedding=embedding,
            chunk_type=chunk_type,
            image_url=image_url,
            source_ref=source_ref,
            picture_class=picture_class,
        )
        for (page_number, chunk_text, chunk_type, image_url, source_ref, picture_class), embedding
        in zip(entries, embeddings)
    ]
    db.add_all(chunk_rows)
    db.commit()


def _upload_extracted_images(
    image_records: list[dict], user_id: int, document_id: uuid.UUID
) -> None:
    """Uploads each extracted picture to Supabase storage and sets
    rec['image_url'] in place. Mutates image_records.
    """
    for rec in image_records:
        safe_ref = rec["source_ref"].lstrip("#/").replace("/", "_")
        image_path = f"{user_id}/{document_id}/images/{safe_ref}.png"
        try:
            supabase.storage.from_(BUCKET_NAME).upload(
                path=image_path,
                file=rec["image_bytes"],
                file_options={"content-type": "image/png"},
            )
            rec["image_url"] = supabase.storage.from_(BUCKET_NAME).get_public_url(image_path)
        except Exception:
            logger.exception(
            "Failed to upload image %s for document_id=%s",
             rec["source_ref"], document_id,
            )
            rec["image_url"] = None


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
            logger.error("Document %s vanished before background processing", document_id)
            return

        try:
            doc, pages = convert_pdf(file_bytes)
            image_records = extract_page_images(doc)
        except Exception:
            logger.exception(
                "PDF extraction failed for document_id=%s filename=%s",
                document_id, filename,
            )
            pages, image_records = [], []

        has_content = any(text for _, text in pages) or bool(image_records)

        if not has_content:
            document.status = "failed"
            db.commit()
            return

        document.page_count = len(pages)
        document.status = "ready"
        db.commit()

        if image_records:
            _upload_extracted_images(image_records, user_id=user_id, document_id=document_id)

        create_chunks_for_document(
            db, document_id=document_id, user_id=user_id, pages=pages, image_records=image_records,
        )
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
    existing = db.query(Document).filter(Document.user_id == user_id).first()
    if existing is not None:
        _delete_document_rows_and_file(existing, user_id, db)

    if file.content_type != "application/pdf":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            "Only PDF files are supported",
        )

    file_bytes = file.file.read()
    if not file_bytes:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Uploaded file is empty")

    document_id = uuid.uuid4()
    storage_path = f"{user_id}/{document_id}.pdf"

    try:
        supabase.storage.from_(BUCKET_NAME).upload(
            path=storage_path,
            file=file_bytes,
            file_options={"content-type": "application/pdf"},
        )
    except Exception as exc:
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY,
            "Failed to upload file to storage",
        ) from exc

    document = Document(
        id=document_id,
        user_id=user_id,
        filename=file.filename,
        storage_path=storage_path,
        status="processing",
    )
    db.add(document)
    db.commit()

    background_tasks.add_task(
        _process_document,
        document_id=document_id,
        user_id=user_id,
        filename=file.filename,
        file_bytes=file_bytes,
    )

    return document


def delete_document(document_id: uuid.UUID, user_id: int, db: Session) -> None:
    document = (
        db.query(Document)
        .filter(Document.id == document_id, Document.user_id == user_id)
        .first()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")

    _delete_document_rows_and_file(document, user_id, db)


def get_document(document_id: uuid.UUID, user_id: int, db: Session) -> Document:
    document = (
        db.query(Document)
        .filter(Document.id == document_id, Document.user_id == user_id)
        .first()
    )
    if document is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Document not found")
    return document