import uvicorn
from fastapi import FastAPI

app = FastAPI(title="FASTA API")


@app.get("/health")
def health():
    return {"status": "ok"}


def start():
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=True)


if __name__ == "__main__":
    start()
