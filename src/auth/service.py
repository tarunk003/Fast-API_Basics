# src/auth/service.py
from fastapi import HTTPException, status
from sqlalchemy.orm import Session
from src.users.entities.model import User
from src.auth.dtos import SignUpRequest, LoginRequest, AuthResponse
from core.security import hash_password, verify_password, generate_access_token


def signup(payload: SignUpRequest, db: Session) -> AuthResponse:
    existing_user = db.query(User).filter(User.email == payload.email).first()
    if existing_user:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Email already registered")

    user = User(
        email=payload.email,
        hashed_password=hash_password(payload.password),
        full_name=payload.full_name,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    access_token = generate_access_token(user.id)
    return AuthResponse(access_token=access_token)


def login(payload: LoginRequest, db: Session) -> AuthResponse:
    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid email or password")

    access_token = generate_access_token(user.id)
    return AuthResponse(access_token=access_token)