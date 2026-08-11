import uvicorn
from fastapi import Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session

from core.database import Base, engine, get_db
from src.auth.router import auth_routes
from src.users.router import user_routes
from src.document.routes import document_routes
from src.rag.router import router as rag_router

Base.metadata.create_all(engine)

app = FastAPI(title="FAST API")

app.include_router(auth_routes)
app.include_router(user_routes)
app.include_router(document_routes)
app.include_router(rag_router)


@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as e:
        db_status = f"error: {str(e)}"

    return {"status": "ok", "database": db_status}


def start():
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    start()
