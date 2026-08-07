from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from core.database import get_db
from src.auth import service
from src.auth.dtos import AuthResponse, LoginRequest, SignUpRequest

auth_routes = APIRouter(prefix="/auth", tags=["auth"])


@auth_routes.post("/signup", response_model=AuthResponse)
def signup(body: SignUpRequest, db: Session = Depends(get_db)):
    return service.signup(body, db)


@auth_routes.post("/login", response_model=AuthResponse)
def login(body: LoginRequest, db: Session = Depends(get_db)):
    return service.login(body, db)
