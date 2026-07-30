from fastapi import FastAPI, Depends
from mockdata import products
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession 
from sqlalchemy.orm import sessionmaker
from sqlalchemy import text
from database import get_db
from constant import DATABASE_URL 

app = FastAPI()

class Product(BaseModel):
    id: int
    name: str
    email: str 

engine = create_async_engine(DATABASE_URL, echo=True)



AsyncSessionLocal = sessionmaker(
    
    engine, class_=AsyncSession, expire_on_commit=False 
)

@app.get("/")
async def root(db : AsyncSession = Depends(get_db)):
    print(DATABASE_URL)
    # result = await db.execute(text("SELECT NOW()"))
    # return {"time": result.scalar()}


@app.get("/contact")
def contact():
    return "You can contact us any time"

@app.get("/products")
def get_products():
    return products 


@app.get("/")
def read_root():
    return {"Hello": "World"}

# Path Params..
@app.get("/products/{product_id}") 
def get_one_product(product_id: int):
    return []

