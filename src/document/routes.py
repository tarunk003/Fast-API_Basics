from fastapi import APIRouter, BackgroundTasks, Depends, UploadFile
from sqlalchemy.orm import Session
import uuid
from core.database import get_db
# NOTE: adjust this import to wherever your get_current_user dependency lives
from src.users.service import get_current_user
from src.document import service
from src.document.dtos import DocumentResponse

document_routes = APIRouter(prefix="/documents", tags=["documents"])


@document_routes.post("/upload", response_model=DocumentResponse)
def upload(
    file: UploadFile,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.upload_document(file, current_user.id, db, background_tasks)

@document_routes.get("/{document_id}", response_model=DocumentResponse)
def get_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    return service.get_document(document_id, current_user.id, db)

@document_routes.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: uuid.UUID,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    service.delete_document(document_id, current_user.id, db)