from fastapi import APIRouter, status
from src.users.service import register
from src.users.entities.dtos import UserCreate


user_routes = APIRouter(prefix="/users", tags=["users"])


@user_routes.post("/register", status_code=status.HTTP_201_CREATED)
def register_route(body: UserCreate):
    return register(body)