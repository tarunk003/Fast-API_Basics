from core.database import Base,engine, get_db
import uvicorn
from fastapi import FastAPI, Depends 
from sqlalchemy.orm import Session
from sqlalchemy import text

Base.metadata.create_all(engine)

app = FastAPI(title="FAST API")

@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        db_status = "ok"
    except Exception as e:
        db_status = f"error: {str(e)}"

    return {
        "status": "ok",
        "database": db_status
    }

def start():
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    start()