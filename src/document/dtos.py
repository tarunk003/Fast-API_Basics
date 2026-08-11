from pydantic import BaseModel
import uuid


class DocumentResponse(BaseModel):
    id: uuid.UUID
    filename: str
    status: str
    page_count: int | None = None

    class Config:
        from_attributes = True
